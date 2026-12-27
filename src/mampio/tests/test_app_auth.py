"""Signing in from the native app through allauth's headless API: every device gets its own access token for the
REST API, by password, Apple, Google or passkey, and can revoke it again."""

import json
import time

import jwt
import pytest
from allauth.account.models import EmailAddress
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.test import Client

from accounts.models import DeviceToken
from mampio.models import ShoppingList
from mampio.tests.conftest import verified_user
from mampio.tests.passkeys import SoftPasskey
from mampio.tests.test_passkeys import PASSWORD, add_passkey, browser, confirm_with_password
from project.settings.base import apple_provider_from_environment, google_provider_from_environment
from mampio.tests.tokens import token_for

pytestmark = pytest.mark.django_db

APP = "/_allauth/app/v1"
LISTS = "/api/v1/shopping-lists/"
REVOKE = "/api/v1/auth/token/"


def app_post(client: Client, path: str, data: dict, **headers: str):
    return client.post(f"{APP}{path}", json.dumps(data), content_type="application/json", headers=headers)


def sign_in(client: Client, email: str = "kai@example.com", password: str = "test-password", **headers: str):
    return app_post(client, "/auth/login", {"email": email, "password": password}, **headers)


def api_get(client: Client, token: str, path: str = LISTS):
    return client.get(path, headers={"Authorization": f"Bearer {token}"})


def list_titles(response) -> list[str]:
    return [record["title"] for record in response.json()]


def test_password_sign_in_gives_the_device_an_access_token_for_the_api(client, user, other_user):
    ShoppingList.objects.create(user=user, title="Mine")
    ShoppingList.objects.create(user=other_user, title="Theirs")

    response = sign_in(client)

    assert response.status_code == 200
    meta = response.json()["meta"]
    assert meta["is_authenticated"] is True
    assert meta["session_token"]
    assert meta["access_token"].startswith("mpa_")
    lists = api_get(Client(), meta["access_token"])
    assert lists.status_code == 200
    assert list_titles(lists) == ["Mine"]


def test_each_device_has_its_own_token_and_the_personal_token_keeps_working(client, user):
    personal = token_for(user)

    phone = sign_in(Client()).json()["meta"]["access_token"]
    tablet = sign_in(Client()).json()["meta"]["access_token"]

    assert phone != tablet
    for token in (phone, tablet, personal.key):
        assert api_get(Client(), token).status_code == 200


def test_the_access_token_is_stored_only_as_a_hash(client, user):
    token = sign_in(client).json()["meta"]["access_token"]

    stored = DeviceToken.objects.get(user=user)
    assert token not in {stored.key_hash, stored.name}
    assert len(stored.key_hash) == 64


def test_a_wrong_password_gives_no_token(client, user):
    response = sign_in(client, password="wrong")

    assert response.status_code == 400
    assert "access_token" not in response.json().get("meta", {})
    assert not DeviceToken.objects.exists()


def test_an_unconfirmed_email_address_gives_no_token(client, db):
    get_user_model().objects.create_user("new@example.com", "test-password")
    EmailAddress.objects.create(email="new@example.com", user=get_user_model().objects.get(), verified=False)

    response = sign_in(client, email="new@example.com")

    assert response.status_code == 401
    assert "verify_email" in [flow["id"] for flow in response.json()["data"]["flows"]]
    assert "access_token" not in response.json()["meta"]
    assert not DeviceToken.objects.exists()


def test_the_device_name_names_the_token(client, user):
    sign_in(client, **{"X-Device-Name": "  Kai's iPhone  "})
    sign_in(Client(), **{"X-Device-Name": "x" * 150})
    sign_in(Client())

    assert sorted(DeviceToken.objects.values_list("name", flat=True)) == ["", "Kai's iPhone", "x" * 100]


def test_revoking_the_token_signs_out_only_this_device(client, user):
    phone = sign_in(Client()).json()["meta"]["access_token"]
    tablet = sign_in(Client()).json()["meta"]["access_token"]

    response = client.delete(REVOKE, headers={"Authorization": f"Bearer {phone}"})

    assert response.status_code == 204
    assert api_get(Client(), phone).status_code == 401
    assert api_get(Client(), tablet).status_code == 200


def test_revoking_needs_a_device_token_and_keeps_the_personal_token(client, user):
    personal = token_for(user)

    response = client.delete(REVOKE, headers={"Authorization": f"Bearer {personal.key}"})

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    assert api_get(Client(), personal.key).status_code == 200


def test_revoking_without_a_token_is_unauthorized(client, user):
    assert client.delete(REVOKE).status_code == 401


@pytest.mark.parametrize("token", ["mpa_not-a-token", "mpa_", "not-a-token"])
def test_an_unknown_access_token_is_rejected(client, user, token):
    response = api_get(client, token)

    assert response.status_code == 401


def test_a_session_token_alone_does_not_open_the_api(client, user):
    session_token = sign_in(client).json()["meta"]["session_token"]

    response = Client().get(LISTS, headers={"X-Session-Token": session_token})

    assert response.status_code == 401


def test_deleting_the_user_ends_their_device_tokens(client, user):
    token = sign_in(client).json()["meta"]["access_token"]

    user.delete()

    assert api_get(Client(), token).status_code == 401


# Native Apple and Google sign-in: the app sends the ID token from the system's SDK.

SIGNING_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def identity_keys(mocker):
    """Answer the provider's key download (Apple's and Google's public keys) with our test key."""
    return mocker.patch(
        "allauth.socialaccount.internal.jwtkit.fetch_key", return_value=("RS256", SIGNING_KEY.public_key())
    )


def id_token(
    *, issuer: str, audience: str, email: str, subject: str = "sub-1", email_verified: bool = True,
    extra: dict[str, str] | None = None,
) -> str:
    now = int(time.time())
    claims = {"iss": issuer, "aud": audience, "sub": subject, "email": email, "email_verified": email_verified,
              "iat": now, "exp": now + 600} | (extra or {})
    return jwt.encode(claims, SIGNING_KEY, algorithm="RS256", headers={"kid": "test"})


@pytest.fixture
def apple_app(settings, monkeypatch):
    monkeypatch.setenv("APPLE_CLIENT_ID", "com.mampio.web")
    monkeypatch.setenv("APPLE_KEY_ID", "KEYID12345")
    monkeypatch.setenv("APPLE_TEAM_ID", "TEAMID1234")
    monkeypatch.setenv("APPLE_PRIVATE_KEY", "-----BEGIN PRIVATE KEY-----\\nkey\\n-----END PRIVATE KEY-----")
    monkeypatch.setenv("APPLE_APP_CLIENT_ID", "com.mampio.app")
    settings.SOCIALACCOUNT_PROVIDERS = apple_provider_from_environment()


@pytest.fixture
def google_app(settings, monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "web.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    monkeypatch.setenv("GOOGLE_APP_CLIENT_ID", "ios.apps.googleusercontent.com")
    settings.SOCIALACCOUNT_PROVIDERS = google_provider_from_environment()


def provider_sign_in(provider: str, client_id: str, token: str, **headers: str):
    return app_post(
        Client(), "/auth/provider/token",
        {"provider": provider, "process": "login", "token": {"client_id": client_id, "id_token": token}},
        **headers,
    )


def provider_sign_up(pending, data: dict, **headers: str):
    """Answer the pending `provider_signup` step that a first Apple or Google sign-in ends with."""
    session = {"X-Session-Token": pending.json()["meta"]["session_token"]}
    return app_post(Client(), "/auth/provider/signup", data, **session, **headers)


def test_native_apple_sign_in_creates_the_account_and_a_device_token(apple_app, identity_keys):
    token = id_token(issuer="https://appleid.apple.com", audience="com.mampio.app", email="new@example.com")

    pending = provider_sign_in("apple", "com.mampio.app", token)
    response = provider_sign_up(
        pending, {"email": "new@example.com", "at_least_18": True}, **{"X-Device-Name": "iPhone"}
    )

    assert response.status_code == 200, response.content
    access_token = response.json()["meta"]["access_token"]
    assert api_get(Client(), access_token).status_code == 200
    created = get_user_model().objects.get(email="new@example.com")
    assert DeviceToken.objects.get(user=created).name == "iPhone"


@pytest.mark.parametrize("confirmation", [{}, {"at_least_18": False}])
def test_native_apple_sign_in_without_confirming_the_age_creates_no_account(apple_app, identity_keys, confirmation):
    token = id_token(issuer="https://appleid.apple.com", audience="com.mampio.app", email="new@example.com")

    pending = provider_sign_in("apple", "com.mampio.app", token)
    response = provider_sign_up(pending, {"email": "new@example.com"} | confirmation)

    assert pending.status_code == 401
    assert "provider_signup" in [flow["id"] for flow in pending.json()["data"]["flows"] if flow.get("is_pending")]
    assert response.status_code == 400
    assert [error["param"] for error in response.json()["errors"]] == ["at_least_18"]
    assert not get_user_model().objects.exists()


def test_native_apple_sign_in_reaches_the_existing_account_with_that_email(apple_app, identity_keys, user):
    token = id_token(issuer="https://appleid.apple.com", audience="com.mampio.app", email=user.email)

    response = provider_sign_in("apple", "com.mampio.app", token)

    assert response.status_code == 200
    assert DeviceToken.objects.get().user == user


def test_an_apple_token_for_another_app_is_refused(apple_app, identity_keys):
    token = id_token(issuer="https://appleid.apple.com", audience="com.example.other", email="new@example.com")

    response = provider_sign_in("apple", "com.mampio.app", token)

    assert response.status_code == 400
    assert not get_user_model().objects.filter(email="new@example.com").exists()
    assert not DeviceToken.objects.exists()


def test_an_unknown_apple_client_id_is_refused(apple_app, identity_keys):
    token = id_token(issuer="https://appleid.apple.com", audience="com.example.other", email="new@example.com")

    response = provider_sign_in("apple", "com.example.other", token)

    assert response.status_code == 400
    assert not DeviceToken.objects.exists()


def test_native_google_sign_in_with_the_ios_client_id(google_app, identity_keys):
    token = id_token(
        issuer="https://accounts.google.com", audience="ios.apps.googleusercontent.com", email="cook@gmail.com"
    )

    pending = provider_sign_in("google", "ios.apps.googleusercontent.com", token)
    response = provider_sign_up(pending, {"email": "cook@gmail.com", "at_least_18": True})

    assert response.status_code == 200, response.content
    assert api_get(Client(), response.json()["meta"]["access_token"]).status_code == 200


def test_the_web_sign_in_buttons_still_use_the_web_apps(apple_app, google_app, settings):
    settings.SOCIALACCOUNT_PROVIDERS = apple_provider_from_environment() | google_provider_from_environment()

    apple = Client().post("/accounts/apple/login/")
    google = Client().post("/accounts/google/login/")

    assert "client_id=com.mampio.web" in apple.url
    assert "client_id=web.apps.googleusercontent.com" in google.url


def test_without_the_web_app_the_app_client_id_is_not_configured(monkeypatch):
    monkeypatch.delenv("APPLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.setenv("APPLE_APP_CLIENT_ID", "com.mampio.app")
    monkeypatch.setenv("GOOGLE_APP_CLIENT_ID", "ios.apps.googleusercontent.com")

    assert apple_provider_from_environment() == {}
    assert google_provider_from_environment() == {}


# Passkeys


@pytest.fixture
def localhost(settings):
    """WebAuthn needs a domain as relying party ID."""
    settings.ALLOWED_HOSTS = ["localhost"]


def test_a_passkey_signs_the_app_in_and_gives_a_device_token(localhost):
    user = verified_user("kai@example.com", PASSWORD)
    passkey = SoftPasskey()
    web = browser()
    web.force_login(user)
    confirm_with_password(web)
    assert add_passkey(web, passkey).status_code == 302
    app = Client(HTTP_HOST="localhost")

    options = app.get(f"{APP}/auth/webauthn/login")
    session_token = options.json()["meta"]["session_token"]
    credential = passkey.sign_in(options.json()["data"]["request_options"])
    response = app_post(app, "/auth/webauthn/login", {"credential": credential},
                        **{"X-Session-Token": session_token, "X-Device-Name": "iPhone"})

    assert response.status_code == 200, response.content
    assert api_get(Client(HTTP_HOST="localhost"), response.json()["meta"]["access_token"]).status_code == 200
    assert DeviceToken.objects.get(user=user).name == "iPhone"


def test_an_unknown_passkey_gives_no_token(localhost, user):
    app = Client(HTTP_HOST="localhost")
    options = app.get(f"{APP}/auth/webauthn/login")
    session_token = options.json()["meta"]["session_token"]
    credential = SoftPasskey().sign_in(options.json()["data"]["request_options"])

    response = app_post(app, "/auth/webauthn/login", {"credential": credential}, **{"X-Session-Token": session_token})

    assert response.status_code == 400
    assert not DeviceToken.objects.exists()


def test_the_headless_api_serves_only_the_app_client(client):
    assert client.get("/_allauth/browser/v1/config").status_code == 404


def test_an_app_sign_up_mails_a_link_to_the_web_confirmation_page(client, mailoutbox):
    response = app_post(
        client, "/auth/signup", {"email": "new@example.com", "password": "a-long-password-9", "at_least_18": True}
    )

    assert response.status_code == 401
    assert "verify_email" in [flow["id"] for flow in response.json()["data"]["flows"] if flow.get("is_pending")]
    assert "http://testserver/accounts/confirm-email/" in mailoutbox[0].body
    assert not DeviceToken.objects.exists()


@pytest.mark.parametrize("confirmation", [{}, {"at_least_18": False}])
def test_an_app_sign_up_without_confirming_the_age_creates_no_account(client, db, mailoutbox, confirmation):
    response = app_post(
        client, "/auth/signup", {"email": "new@example.com", "password": "a-long-password-9"} | confirmation
    )

    assert response.status_code == 400
    assert [error["param"] for error in response.json()["errors"]] == ["at_least_18"]
    assert not get_user_model().objects.exists()
    assert mailoutbox == []


def test_an_app_password_reset_mails_a_link_to_the_web_reset_page(client, user, mailoutbox):
    response = app_post(client, "/auth/password/request", {"email": user.email})

    assert response.status_code == 200
    assert "http://testserver/accounts/password/reset/key/" in mailoutbox[0].body


def test_the_app_signs_in_and_writes_without_a_csrf_token(user, shopping_list):
    app = Client(enforce_csrf_checks=True)

    signed_in = app_post(app, "/auth/login", {"email": user.email, "password": "test-password"})
    token = signed_in.json()["meta"]["access_token"]
    added = app.post(f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/", {"name": "Milk"},
                     content_type="application/json", headers={"Authorization": f"Bearer {token}"})

    assert signed_in.status_code == 200
    assert added.status_code == 200
