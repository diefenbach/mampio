"""Shared fixtures: verified users, a shopping list, a cleared rate-limit cache, a reset language, a faked
network fetch for recipe image URLs, and a real media folder."""

import asyncio
import io
from collections.abc import Generator
from pathlib import Path

import pytest
from allauth.account import app_settings as account_settings
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from PIL import Image

from django.utils import translation
from django.utils.translation import gettext_lazy as _

from mampio.image_download import ImageDownloadError
from mampio.models import ShoppingList
from mampio.tests.gemini import gemini as gemini


def _without_running_event_loop() -> Generator[None, object, object]:
    """Hide an event loop that a browser test left running in this thread, and put it back afterwards.

    pytest-playwright's sync API starts its session-scoped Playwright on an event loop that stays
    marked as running in the main thread until the session ends. When xdist gives a browser test
    and these tests to the same worker, `async_to_sync` (MCP tools) then refuses to run. The loop is
    hidden in every phase, setup included: Django keeps a different connection while a loop runs, so
    pytest-django must open the test transaction on the same connection the test then uses. The
    phase hooks (unlike pytest_runtest_protocol) apply only to the tests below this conftest, so the
    browser tests keep their loop.
    """
    loop = asyncio.events._get_running_loop()
    asyncio.events._set_running_loop(None)
    try:
        return (yield)
    finally:
        asyncio.events._set_running_loop(loop)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, object, object]:
    """Run fixture setup, including pytest-django's test transaction, without the browser tests' loop."""
    return (yield from _without_running_event_loop())


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    """Run the test without the browser tests' loop."""
    return (yield from _without_running_event_loop())


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None) -> Generator[None, object, object]:
    """Run fixture teardown, including the rollback, without the browser tests' loop.

    After the last test the session's fixtures are torn down in this phase too, Playwright among
    them, which needs its loop: a session finalizer added now runs first among them and puts it back.
    """
    loop = asyncio.events._get_running_loop()
    if nextitem is None and loop is not None:
        item.session.addfinalizer(lambda: asyncio.events._set_running_loop(loop))
    return (yield from _without_running_event_loop())


@pytest.fixture(autouse=True)
def clear_rate_limits():
    """allauth keeps its rate limits in the cache, which would leak between tests."""
    cache.clear()


@pytest.fixture(autouse=True)
def reset_language():
    """A request leaves its language active in the thread (LocaleMiddleware), which would leak between tests."""
    yield
    translation.deactivate()


def verified_user(email, password="test-password"):
    user = get_user_model().objects.create_user(email, password)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


def sign_in_with_password(client: Client, user, password: str = "test-password") -> None:
    """Sign in on the sign-in page. Unlike `force_login`, it counts as having just confirmed access."""
    response = client.post(reverse("account_login"), {"login": user.email, "password": password})
    assert response.status_code == 302


def age_sign_in(client: Client) -> None:
    """Make the session's sign-in older than the time in which allauth asks for no confirmation of access."""
    session = client.session
    for record in session["account_authentication_methods"]:
        record["at"] -= account_settings.REAUTHENTICATION_TIMEOUT + 1
    session.save()


@pytest.fixture(autouse=True)
def fetch_image(mocker):
    """Replace the network fetch of image URLs, so no test reaches the network.

    By default every download fails as if the server were unreachable; `image_server` makes it
    return a real image instead.
    """
    return mocker.patch(
        "mampio.image_download.fetch_image_bytes",
        side_effect=ImageDownloadError(_("The image server could not be reached.")),
    )


@pytest.fixture
def image_server(fetch_image):
    """Make every image URL answer with a small PNG; returns the mock to inspect the URLs."""
    picture = io.BytesIO()
    Image.new("RGB", (64, 48), "orange").save(picture, "PNG")
    fetch_image.side_effect = None
    fetch_image.return_value = picture.getvalue()
    return fetch_image


@pytest.fixture
def media_folder(settings, tmp_path) -> Path:
    """Store files in a real folder, as in production, instead of in memory; empty at first."""
    settings.STORAGES = {**settings.STORAGES, "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    return tmp_path


@pytest.fixture
def user(db):
    return verified_user(email="kai@example.com")


@pytest.fixture
def other_user(db):
    return verified_user(email="other@example.com")


@pytest.fixture
def shopping_list(user):
    return ShoppingList.objects.create(user=user, title="Wocheneinkauf")
