"""Shared fixtures: verified users, a shopping list, a cleared rate-limit cache, a reset language, and a faked
network fetch for recipe image URLs."""

import asyncio
import io

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from PIL import Image

from django.utils import translation
from django.utils.translation import gettext_lazy as _

from mampio.image_download import ImageDownloadError
from mampio.models import ShoppingList


@pytest.fixture(autouse=True)
def no_running_event_loop():
    """Hide an event loop that a browser test left running in this thread.

    pytest-playwright's sync API starts its session-scoped Playwright on an event loop that stays
    marked as running in the main thread until the session ends. When xdist gives a browser test
    and these tests to the same worker, `async_to_sync` (MCP tools) then refuses to run. The loop
    is put back after the test, so the following browser tests keep working.
    """
    loop = asyncio.events._get_running_loop()
    asyncio.events._set_running_loop(None)
    yield
    asyncio.events._set_running_loop(loop)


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
def user(db):
    return verified_user(email="kai@example.com")


@pytest.fixture
def other_user(db):
    return verified_user(email="other@example.com")


@pytest.fixture
def shopping_list(user):
    return ShoppingList.objects.create(user=user, title="Wocheneinkauf")
