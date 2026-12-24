"""A session alone, borrowed or stolen, must not be enough to take over an account: creating or reading the personal
token and changing email addresses ask for the password again once the sign-in is a few minutes old."""

import re

import pytest
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.sessions.backends.db import SessionStore
from django.test import Client
from django.urls import reverse, reverse_lazy
from rest_framework.authtoken.models import Token

from mampio.tests.conftest import age_sign_in, sign_in_with_password
from mampio.tests.language import browser_language
from mampio.tests.test_app_auth import api_get, app_post, sign_in
from mampio.tests.test_registration import GOOGLE_PROVIDERS, complete_google_login

pytestmark = pytest.mark.django_db

SETTINGS = reverse_lazy("mampio:settings")
HELP = reverse_lazy("mampio:help")
TOKEN_URL = reverse_lazy("mampio:settings-api-token")
EMAIL_URL = reverse_lazy("account_email")
CONFIRM = reverse_lazy("account_reauthenticate")
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def old_session(client, user) -> Client:
    """The browser of a user who signed in a while ago."""
    sign_in_with_password(client, user)
    age_sign_in(client)
    return client


def confirm(client: Client, asked, password: str = "test-password"):
    """Answer the page a refused request was sent to."""
    return client.post(asked.url, {"password": password})


def addresses(user) -> dict[str, bool]:
    """The user's email addresses and whether each is the primary one."""
    return dict(EmailAddress.objects.filter(user=user).values_list("email", "primary"))


def test_creating_a_token_asks_for_the_password_and_then_creates_it(old_session, user):
    asked = old_session.post(TOKEN_URL, {"action": "create"})

    assert asked.status_code == 302
    assert asked.url.startswith(str(CONFIRM))
    assert not Token.objects.exists()

    confirmed = confirm(old_session, asked)

    assert confirmed.url == f"{SETTINGS}#settings-api"
    assert api_get(Client(), Token.objects.get(user=user).key).status_code == 200


def test_a_wrong_password_creates_no_token(old_session):
    asked = old_session.post(TOKEN_URL, {"action": "create"})

    refused = confirm(old_session, asked, password="wrong")

    assert refused.status_code == 200
    assert not Token.objects.exists()


def test_replacing_a_token_asks_first_and_keeps_the_old_one(old_session, user):
    key = Token.objects.create(user=user).key

    old_session.post(TOKEN_URL, {"action": "create"})

    assert Token.objects.get(user=user).key == key


def test_with_htmx_the_whole_page_goes_to_the_confirmation_and_back(old_session, user):
    """A plain redirect would put the confirmation page into the card, and its answer would be a bare card."""
    asked = old_session.post(TOKEN_URL, {"action": "create"}, **HTMX)

    assert asked.content == b""
    assert not Token.objects.exists()
    confirmed = old_session.post(asked["HX-Redirect"], {"password": "test-password"})
    assert confirmed.url == f"{SETTINGS}#settings-api"
    assert Token.objects.filter(user=user).exists()


def test_deleting_a_token_never_asks(old_session, user):
    """Taking access away must stay quick, for example after a token leaked."""
    Token.objects.create(user=user)

    old_session.post(TOKEN_URL, {"action": "revoke"})

    assert not Token.objects.exists()


@pytest.mark.parametrize("path", [SETTINGS, HELP], ids=["settings", "help"])
def test_an_existing_token_is_not_in_the_page_until_access_is_confirmed(old_session, user, path):
    key = Token.objects.create(user=user).key

    locked = old_session.get(path).content.decode()

    assert key not in locked
    link = f"{CONFIRM}?next={path}%23{'settings-api' if path == SETTINGS else 'assistants'}"
    assert f'href="{link}"' in locked

    confirmed = old_session.post(link, {"password": "test-password"})
    assert key in old_session.get(confirmed.url).content.decode()


@pytest.mark.parametrize(
    "change",
    [
        {"action_add": "", "email": "attacker@example.com"},
        {"action_primary": "", "email": "second@example.com"},
        {"action_remove": "", "email": "second@example.com"},
    ],
    ids=["add", "make primary", "remove"],
)
def test_changing_email_addresses_asks_for_the_password_first(old_session, user, change, mailoutbox):
    EmailAddress.objects.create(user=user, email="second@example.com", verified=True)
    before = addresses(user)

    asked = old_session.post(EMAIL_URL, change)

    assert asked.status_code == 302
    assert asked.url.startswith(str(CONFIRM))
    assert addresses(user) == before
    assert mailoutbox == []

    confirm(old_session, asked)

    assert addresses(user) != before


def test_connecting_a_google_account_asks_for_the_password_first(old_session, user, settings, mocker):
    """An attacker's own Google account, once connected, would keep signing in to the user's account."""
    settings.SOCIALACCOUNT_PROVIDERS = GOOGLE_PROVIDERS
    claims = {"sub": "google-1", "email": "someone@gmail.com", "email_verified": True}

    asked = complete_google_login(old_session, mocker, claims, process="connect")

    assert asked.url.startswith(str(CONFIRM))
    assert not SocialAccount.objects.exists()

    confirm(old_session, asked)

    assert SocialAccount.objects.get().user == user


def test_removing_a_google_account_asks_for_the_password_first(old_session, user, settings):
    settings.SOCIALACCOUNT_PROVIDERS = GOOGLE_PROVIDERS
    connected = SocialAccount.objects.create(user=user, provider="google", uid="google-1")

    asked = old_session.post(reverse("socialaccount_connections"), {"account": connected.pk})

    assert asked.url.startswith(str(CONFIRM))
    assert SocialAccount.objects.filter(pk=connected.pk).exists()


def test_the_app_must_confirm_access_before_adding_an_email_address(user):
    app = Client()
    session = {"X-Session-Token": sign_in(app).json()["meta"]["session_token"]}
    stored = SessionStore(session["X-Session-Token"])
    for record in stored["account_authentication_methods"]:
        record["at"] -= 3600
    stored.save()

    refused = app_post(app, "/account/email", {"email": "attacker@example.com"}, **session)

    assert refused.status_code == 401
    assert "reauthenticate" in [flow["id"] for flow in refused.json()["data"]["flows"]]
    assert list(addresses(user)) == [user.email]

    assert app_post(app, "/auth/reauthenticate", {"password": "test-password"}, **session).status_code == 200
    app_post(app, "/account/email", {"email": "mine@example.com"}, **session)
    assert "mine@example.com" in addresses(user)


def test_a_user_without_a_password_confirms_with_a_code_by_email(old_session, user, mailoutbox):
    user.set_unusable_password()
    user.save()
    old_session.force_login(user)

    asked = old_session.post(TOKEN_URL, {"action": "create"})

    assert asked.url.startswith(reverse("account_request_reauthentication_code"))
    assert not Token.objects.exists()

    code_form = old_session.post(asked.url, {"recipient": user.email})
    code = re.search(r"^[A-Z0-9]{3,}(-[A-Z0-9]+)*$", mailoutbox[-1].body, re.M).group()
    old_session.post(code_form.url, {"action": "verify", "code": code})

    assert Token.objects.filter(user=user).exists()


def test_shortly_after_signing_in_nothing_asks_again(client, user):
    sign_in_with_password(client, user)

    client.post(TOKEN_URL, {"action": "create"})
    client.post(EMAIL_URL, {"action_add": "", "email": "mine@example.com"})

    assert Token.objects.filter(user=user).exists()
    assert "mine@example.com" in addresses(user)


def test_the_locked_token_offers_to_show_it_in_german(old_session, user):
    Token.objects.create(user=user)

    with browser_language(old_session, "de"):
        content = old_session.get(SETTINGS).content.decode()

    assert "Zum Anzeigen bestätigst du kurz, dass du es bist." in content
