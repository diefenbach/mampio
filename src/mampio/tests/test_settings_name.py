"""The optional name in the account card of the settings: saving, changing and deleting it, and who may."""

import html
import re

import pytest
from allauth.socialaccount.models import SocialAccount
from django.urls import reverse

from accounts.models import User
from mampio.tests.language import browser_language
from mampio.tests.test_app_auth import (
    apple_app as apple_app,
    google_app as google_app,
    identity_keys as identity_keys,
)
from mampio.tests.test_sign_in_without_name import configured_providers as configured_providers, web_sign_in

pytestmark = pytest.mark.django_db

SETTINGS = reverse("mampio:settings")
NAME = reverse("mampio:settings-name")
HTMX = {"HTTP_HX_REQUEST": "true"}


def stored_name(user: User) -> tuple[str, str]:
    """Return the first and last name in the database."""
    return User.objects.values_list("first_name", "last_name").get(pk=user.pk)


def shown_name(response) -> str:
    """Return what the name field of the page or fragment holds."""
    [field] = re.findall(r'<input[^>]* name="name"[^>]*>', response.content.decode())
    value = re.search(r' value="([^"]*)"', field)
    return html.unescape(value[1]) if value else ""


@pytest.fixture
def named(client, user):
    """A signed-in user from before, with a first and a last name."""
    user.first_name, user.last_name = "Kai", "Muster"
    user.save()
    client.force_login(user)
    return user


def test_htmx_saves_the_trimmed_name_and_returns_only_the_form(client, user, other_user):
    client.force_login(user)

    response = client.post(NAME, {"name": "  Anna <3 Ünal "}, **HTMX)

    content = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in content
    assert "Saved" in content
    assert shown_name(response) == "Anna <3 Ünal"
    assert stored_name(user) == ("Anna <3 Ünal", "")
    assert stored_name(other_user) == ("", "")
    assert shown_name(client.get(SETTINGS)) == "Anna <3 Ünal"


def test_without_javascript_the_name_is_saved_and_the_whole_page_shown(client, user):
    client.force_login(user)

    response = client.post(NAME, {"name": "Anna"})

    content = response.content.decode()
    assert response.status_code == 200
    assert "<html" in content
    # Only the name says so, not the meals card above it.
    assert content.count("Saved") == 1
    assert shown_name(response) == "Anna"
    assert stored_name(user) == ("Anna", "")


def test_an_old_first_and_last_name_are_shown_and_saved_as_one(client, named):
    page = client.get(SETTINGS)
    assert shown_name(page) == "Kai Muster"

    client.post(NAME, {"name": shown_name(page)}, **HTMX)

    assert stored_name(named) == ("Kai Muster", "")
    assert shown_name(client.get(SETTINGS)) == "Kai Muster"


@pytest.mark.parametrize("empty", ["", "   "])
def test_an_empty_name_deletes_the_stored_one(client, named, empty):
    response = client.post(NAME, {"name": empty}, **HTMX)

    assert "Saved" in response.content.decode()
    assert shown_name(response) == ""
    assert stored_name(named) == ("", "")


def test_a_name_that_is_too_long_is_refused_and_stays_in_the_field(client, named):
    too_long = "x" * 151

    page = client.post(NAME, {"name": too_long})
    form = client.post(NAME, {"name": too_long}, **HTMX)

    assert page.status_code == 422
    # HTMX swaps only successful responses by default, so the form with its error comes back as 200.
    assert form.status_code == 200
    for response in (page, form):
        content = response.content.decode()
        assert "at most 150 characters" in content
        assert "Saved" not in content
        assert shown_name(response) == too_long
    assert stored_name(named) == ("Kai", "Muster")

    client.post(NAME, {"name": "x" * 150})
    assert stored_name(named) == ("x" * 150, "")


@pytest.mark.parametrize("headers", [{}, HTMX])
def test_a_signed_out_request_is_sent_to_the_sign_in_and_changes_nothing(client, named, headers):
    client.logout()

    response = client.post(NAME, {"name": "Mallory"}, **headers)

    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))
    assert stored_name(named) == ("Kai", "Muster")


def test_opening_the_address_of_the_form_leads_back_to_the_settings(client, named):
    """The language switch and a reload in the address bar come here after a save without JavaScript."""
    response = client.get(NAME, follow=True)

    assert response.redirect_chain == [(f"{SETTINGS}#settings-account", 302)]
    assert shown_name(response) == "Kai Muster"


@pytest.mark.usefixtures("identity_keys", "configured_providers")
@pytest.mark.parametrize("provider", ["google", "apple"])
@pytest.mark.parametrize("name", ["Anna", ""])
def test_a_later_google_or_apple_sign_in_keeps_the_entered_or_deleted_name(client, mocker, named, provider, name):
    client.post(NAME, {"name": name}, **HTMX)
    client.logout()

    response = web_sign_in(client, mocker, provider, named.email)

    assert response.url == reverse("mampio:home")
    assert SocialAccount.objects.filter(user=named, provider=provider).exists()
    assert stored_name(named) == (name, "")


def test_the_form_explains_itself_in_german(client, user):
    client.force_login(user)

    with browser_language(client, "de"):
        content = client.get(SETTINGS).content.decode()

    assert "Freiwillig. Damit weiß der Betreiber von Mampio, wer du bist; sonst sieht den Namen niemand." in content
