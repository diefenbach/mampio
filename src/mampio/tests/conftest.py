"""Shared fixtures: verified users, a shopping list, a cleared rate-limit cache, and a faked
network fetch for recipe image URLs."""

import io

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.cache import cache
from PIL import Image

from django.utils.translation import gettext_lazy as _

from mampio.image_download import ImageDownloadError
from mampio.models import ShoppingList


@pytest.fixture(autouse=True)
def clear_rate_limits():
    """allauth keeps its rate limits in the cache, which would leak between tests."""
    cache.clear()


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
