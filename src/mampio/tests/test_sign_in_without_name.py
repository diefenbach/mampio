"""Google and Apple sign-in ask for no name and store none, on the web and in the app, even when the provider sends
one. Only the providers' HTTP endpoints are faked."""

import json
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from allauth.socialaccount.models import SocialAccount
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

from accounts.models import User
from mampio.tests.test_app_auth import (
    apple_app as apple_app,
    google_app as google_app,
    id_token,
    identity_keys as identity_keys,
    provider_sign_in,
    provider_sign_up,
)
from project.settings.base import apple_provider_from_environment, google_provider_from_environment

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("identity_keys")]

# Google sends the name inside its ID token.
NAME_CLAIMS = {
    "name": "Annegret Beispiel",
    "given_name": "Annegret",
    "family_name": "Beispiel",
    "picture": "https://lh3.googleusercontent.com/a/annegret",
}
# Apple sends the name beside its token, in a form field of the browser's answer.
APPLE_USER = json.dumps({"name": {"firstName": "Annegret", "lastName": "Beispiel"}, "email": "cook@example.com"})
ISSUERS = {"google": "https://accounts.google.com", "apple": "https://appleid.apple.com"}
WEB_CLIENTS = {"google": "web.apps.googleusercontent.com", "apple": "com.mampio.web"}
IOS_CLIENT = "ios.apps.googleusercontent.com"
TOKEN_URLS = {"google": "https://oauth2.googleapis.com/token", "apple": "https://appleid.apple.com/auth/token"}
PROVIDERS = pytest.mark.parametrize("provider", ["google", "apple"])


@pytest.fixture(autouse=True)
def configured_providers(apple_app, google_app, settings, monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    monkeypatch.setenv("APPLE_PRIVATE_KEY", key.decode())
    settings.SOCIALACCOUNT_PROVIDERS = apple_provider_from_environment() | google_provider_from_environment()


def web_sign_in(client: Client, mocker, provider: str, email: str):
    """Walk through the provider's web sign-in; the provider sends the name although nobody asked for it."""
    start = client.post(reverse(f"{provider}_login"))
    answer = {"code": "code", "state": parse_qs(urlparse(start.url).query)["state"][0]}
    callback = reverse(f"{provider}_callback")
    if provider == "apple":
        # Apple's answer is a cross-site POST without our cookies.
        form_post = Client().post(callback, answer | {"user": APPLE_USER})
        client.cookies["apple-login-session"] = form_post.cookies["apple-login-session"].value
        callback, answer = form_post.url, {}

    def token_endpoint(session: requests.Session, method: str, url: str, **kwargs) -> requests.Response:
        assert url == TOKEN_URLS[provider]
        token = id_token(issuer=ISSUERS[provider], audience=WEB_CLIENTS[provider], email=email,
                         extra=NAME_CLAIMS if provider == "google" else {})
        response = requests.Response()
        response.status_code = 200
        response.headers["content-type"] = "application/json"
        response._content = json.dumps({"access_token": "access", "expires_in": 3600, "id_token": token}).encode()
        return response

    mocker.patch("requests.Session.request", autospec=True, side_effect=token_endpoint)
    return client.get(callback, answer or None)


def google_app_sign_in(email: str):
    """Sign in as app builds before 9 do, whose Google token carries the name. Apple's token never does."""
    token = id_token(issuer=ISSUERS["google"], audience=IOS_CLIENT, email=email, extra=NAME_CLAIMS)
    return provider_sign_in("google", IOS_CLIENT, token)


def assert_no_name_stored(user: User, provider: str, email: str) -> None:
    account = SocialAccount.objects.get(user=user, provider=provider)
    assert (user.first_name, user.last_name) == ("", "")
    assert account.uid == "sub-1"
    assert account.extra_data["email"] == email
    assert not account.extra_data.keys() & NAME_CLAIMS.keys()


@pytest.mark.parametrize(("provider", "scope"), [("google", {"openid", "email"}), ("apple", {"email"})])
def test_the_web_sign_in_asks_the_provider_only_for_the_email_address(client, provider, scope):
    response = client.post(reverse(f"{provider}_login"))

    assert set(parse_qs(urlparse(response.url).query)["scope"][0].split()) == scope


@PROVIDERS
def test_a_web_sign_up_stores_no_name(client, mocker, provider):
    web_sign_in(client, mocker, provider, "cook@example.com")
    # What waits for the sign-up form in the session holds no name either.
    assert "Annegret" not in json.dumps(dict(client.session))
    client.post(reverse("socialaccount_signup"), {"email": "cook@example.com", "at_least_18": "on"})

    assert client.get(reverse("mampio:home")).status_code == 200
    assert_no_name_stored(get_user_model().objects.get(), provider, "cook@example.com")


def test_an_app_sign_up_stores_no_name():
    pending = google_app_sign_in("cook@example.com")
    response = provider_sign_up(pending, {"email": "cook@example.com", "at_least_18": True})

    assert response.status_code == 200, response.content
    assert_no_name_stored(get_user_model().objects.get(), "google", "cook@example.com")


@PROVIDERS
def test_linking_an_existing_account_by_its_email_address_stores_no_name(client, mocker, user, provider):
    response = web_sign_in(client, mocker, provider, user.email)

    assert response.url == reverse("mampio:home")
    user.refresh_from_db()
    assert_no_name_stored(user, provider, user.email)


@pytest.mark.parametrize(("provider", "way"), [("google", "web"), ("apple", "web"), ("google", "app")])
def test_an_account_from_before_is_found_by_the_providers_id_and_keeps_its_stored_name(
    client, mocker, user, provider, way
):
    user.first_name, user.last_name = "Kai", "Muster"
    user.save()
    SocialAccount.objects.create(user=user, provider=provider, uid="sub-1", extra_data={"email": user.email})

    # The address at the provider has changed since, so only its ID leads to the account.
    if way == "web":
        response = web_sign_in(client, mocker, provider, "moved@example.com")
        assert response.url == reverse("mampio:home")
    else:
        assert google_app_sign_in("moved@example.com").status_code == 200

    user = get_user_model().objects.get()
    assert (user.first_name, user.last_name) == ("Kai", "Muster")
    extra_data = SocialAccount.objects.get(user=user).extra_data
    assert extra_data["email"] == "moved@example.com"
    assert not extra_data.keys() & NAME_CLAIMS.keys()
