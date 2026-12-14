"""Browser test fixtures: verified users and a signed-in Playwright page against the live server.
"""

import os
import threading

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.servers.basehttp import ThreadedWSGIServer
from django.utils.translation import gettext_lazy as _
from pytest_django.live_server_helper import LiveServer

from mampio.image_download import ImageDownloadError

# Playwright's sync API owns an event loop while browser tests run. Django's ORM
# stays synchronous in these tests, so permit it only in this pytest process.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")


class SerializedWSGIServer(ThreadedWSGIServer):
    """The live server's WSGI server, handling one request at a time.

    With the in-memory SQLite test database, every request thread uses the test thread's single
    connection. Overlapping requests (a fast double click sends two) raced on it, and a page could
    come back without its data, as a 404, or as a 500. Connections still get their own threads, so
    an idle browser connection never blocks the server.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.request_lock = threading.Lock()

    def get_app(self):
        """Return the Django application wrapped so that only one request runs it at a time."""
        app = super().get_app()

        def serialized_app(environ, start_response):
            with self.request_lock:
                return app(environ, start_response)

        return serialized_app


@pytest.fixture(scope="session")
def live_server(request):
    """pytest-django's live server, but with `SerializedWSGIServer`."""
    addr = (
        request.config.getvalue("liveserver")
        or os.getenv("DJANGO_LIVE_TEST_SERVER_ADDRESS")
        or "localhost"
    )
    server = LiveServer(addr, start=False)
    server.thread.server_class = SerializedWSGIServer
    server.start()
    yield server
    server.stop()


@pytest.fixture(autouse=True)
def clear_rate_limits():
    """allauth keeps its rate limits in the cache, which would leak between tests."""
    cache.clear()


def verified_user(email, password="test-password"):
    user = get_user_model().objects.create_user(email, password)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


@pytest.fixture
def user(db):
    return verified_user(email="e2e-user@example.com")


@pytest.fixture
def other_user(db):
    return verified_user(email="e2e-other@example.com")


@pytest.fixture
def authenticated_page(page, live_server, user):
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in").click()
    page.get_by_role("heading", name="Shopping lists").wait_for()
    return page


@pytest.fixture(autouse=True)
def fetch_image(mocker):
    """Replace the network fetch of recipe image URLs: browser tests never reach the network.

    The live server runs in this process, so the patch applies to its requests too.
    """
    return mocker.patch(
        "mampio.image_download.fetch_image_bytes",
        side_effect=ImageDownloadError(_("The image server could not be reached.")),
    )


@pytest.fixture
def served_media(settings, tmp_path):
    """Store uploads on disk in a temporary folder and let the live server serve them at /media/."""
    settings.MEDIA_ROOT = tmp_path
    settings.STORAGES = {**settings.STORAGES, "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.ROOT_URLCONF = "media_urls"
