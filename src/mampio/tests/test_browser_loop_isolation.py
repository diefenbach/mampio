"""Database tests that run after a browser test in the same xdist worker keep their test transaction.

pytest-playwright leaves its event loop marked as running in the worker's main thread. Django keeps
one connection per thread while no loop runs and another per async context while one does, so a
test must open its transaction and run its body with the loop in the same state. The scenario runs
in its own pytest process with this directory's conftest, because the loop it leaves behind would
break browser tests later in this worker.
"""

import os
import subprocess
import sys
from pathlib import Path

import mampio

SRC = Path(mampio.__file__).resolve().parent.parent

# pytest-django keeps the collection order within the tests marked django_db: browser/ before unit/.
BROWSER_TEST = """
import asyncio

import pytest


@pytest.fixture(scope="session")
def playwright_loop():
    # Like pytest-playwright: a loop marked as running in this thread for the rest of the session,
    # which Playwright needs again when it stops at the end of the session.
    loop = asyncio.new_event_loop()
    asyncio.events._set_running_loop(loop)
    yield
    assert asyncio.events._get_running_loop() is loop


@pytest.mark.django_db
def test_a_browser_test_keeps_its_loop(playwright_loop):
    assert asyncio.events._get_running_loop() is not None
"""

UNIT_TESTS = """
import pytest
from django.contrib.auth import get_user_model


@pytest.mark.django_db
def test_writes_a_user():
    get_user_model().objects.create_user("kai@example.com", "test-password")


@pytest.mark.django_db
def test_the_user_from_the_previous_test_is_gone():
    assert not get_user_model().objects.exists()


def test_the_last_test_of_the_session():
    # Without a database, so it runs after the later browser test and the session ends in its teardown.
    pass
"""

# Runs last (no database), as a browser test after the unit tests in the same worker would.
LATER_BROWSER_TEST = """
import asyncio


def test_a_later_browser_test_still_has_its_loop():
    assert asyncio.events._get_running_loop() is not None
"""


def test_database_tests_after_a_browser_test_are_rolled_back_and_browser_tests_keep_their_loop(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "browser").mkdir()
    (tmp_path / "browser" / "test_browser.py").write_text(BROWSER_TEST)
    # The unit tests get this directory's conftest, the browser test does not (as e2e/ in this project).
    (tmp_path / "unit").mkdir()
    (tmp_path / "unit" / "conftest.py").write_text("from mampio.tests.conftest import *  # noqa: F403\n")
    (tmp_path / "unit" / "test_unit.py").write_text(UNIT_TESTS)
    (tmp_path / "browser" / "test_later_browser.py").write_text(LATER_BROWSER_TEST)
    env = {
        **os.environ,
        "PYTHONPATH": str(SRC),
        "DJANGO_SETTINGS_MODULE": "project.settings.test",
        # As in e2e/conftest.py: the browser test's loop makes Django refuse synchronous queries otherwise.
        "DJANGO_ALLOW_ASYNC_UNSAFE": "true",
    }

    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "-p", "no:xdist", str(tmp_path)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "5 passed" in result.stdout
