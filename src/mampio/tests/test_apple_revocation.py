"""Deleting an account revokes its Sign in with Apple tokens, on the web and through the API. Only Apple's HTTP
endpoints are faked."""

import json
import logging
from collections.abc import Callable
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
import requests
from allauth.socialaccount.models import SocialAccount
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import connection
from django.test import Client
from django.urls import reverse

from accounts.apple import APPLE_REFRESH_TOKEN_SESSION_KEY
from accounts.models import DeviceToken
from mampio.tests.test_app_auth import id_token, identity_keys as identity_keys
from project.settings.base import apple_provider_from_environment

pytestmark = pytest.mark.django_db

WEB_URL = reverse("mampio:account-delete")
API_URL = "/api/v1/account/delete/"
TOKEN_URL = "https://appleid.apple.com/auth/token"
REVOKE_URL = "https://appleid.apple.com/auth/revoke"
SERVICES_ID = "com.mampio.web"
BUNDLE_ID = "com.mampio.app"
KEY = ec.generate_private_key(ec.SECP256R1())
HINT = "remove Mampio in the settings of your Apple Account"


class FakeApple:
    """Apple's token and revoke endpoints: knows which client each code and token belongs to."""

    def __init__(self) -> None:
        self.codes = {"fresh-code": (BUNDLE_ID, "apple-1"), "foreign-code": (BUNDLE_ID, "apple-2"),
                      "web-code": (SERVICES_ID, "apple-1")}
        self.tokens = {"web-refresh": SERVICES_ID}
        self.revoked: list[tuple[str, str]] = []
        self.requests: list[str] = []
        self.failure: Callable[[str], requests.Response | None] = lambda url: None

    def request(self, session: requests.Session, method: str, url: str, **kwargs) -> requests.Response:
        """Stand in for requests.Session.request."""
        assert url in (TOKEN_URL, REVOKE_URL) and method.upper() == "POST"
        assert 0 < kwargs["timeout"] <= 5
        self.requests.append(url)
        failure = self.failure(url)
        if failure is not None:
            return failure
        data = kwargs["data"]
        claims = jwt.decode(data["client_secret"], KEY.public_key(), algorithms=["ES256"],
                            audience="https://appleid.apple.com", issuer="TEAMID1234")
        if claims["sub"] != data["client_id"] or jwt.get_unverified_header(data["client_secret"])["kid"] != "KEYID12345":
            return answer(400, {"error": "invalid_client"})
        if url == TOKEN_URL:
            client_id, subject = self.codes.pop(data["code"], ("", ""))
            native = client_id == BUNDLE_ID
            if client_id != data["client_id"] or native == ("redirect_uri" in data):
                return answer(400, {"error": "invalid_grant"})
            refresh_token = f"refresh-of-{data['code']}"
            self.tokens[refresh_token] = client_id
            return answer(200, {
                "access_token": "access", "expires_in": 3600, "refresh_token": refresh_token,
                "id_token": id_token(issuer="https://appleid.apple.com", audience=client_id,
                                     email="kai@example.com", subject=subject),
            })
        if self.tokens.get(data["token"]) != data["client_id"] or data["token_type_hint"] != "refresh_token":
            return answer(400, {"error": "invalid_grant"})
        self.revoked.append((data["client_id"], data["token"]))
        return answer(200, None)


def answer(status: int, body: dict | None) -> requests.Response:
    """Build a response as requests returns it."""
    response = requests.Response()
    response.status_code = status
    response._content = b"" if body is None else json.dumps(body).encode()
    return response


def unreachable(url: str) -> requests.Response:
    raise requests.ConnectTimeout("timed out")


@pytest.fixture
def apple(settings, monkeypatch, mocker) -> FakeApple:
    """Configure Apple sign-in for the web and the app, and answer in place of Apple's servers."""
    pem = KEY.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    monkeypatch.setenv("APPLE_CLIENT_ID", SERVICES_ID)
    monkeypatch.setenv("APPLE_KEY_ID", "KEYID12345")
    monkeypatch.setenv("APPLE_TEAM_ID", "TEAMID1234")
    monkeypatch.setenv("APPLE_PRIVATE_KEY", pem.replace("\n", "\\n"))
    monkeypatch.setenv("APPLE_APP_CLIENT_ID", BUNDLE_ID)
    settings.SOCIALACCOUNT_PROVIDERS = apple_provider_from_environment()
    fake = FakeApple()
    mocker.patch("requests.Session.request", autospec=True, side_effect=fake.request)
    return fake


def connect_apple(user) -> None:
    SocialAccount.objects.create(user=user, provider="apple", uid="apple-1", extra_data={"sub": "apple-1"})


def delete_on_the_web(client, user, confirmation: str = "test-password", refresh_token: str = ""):
    """Delete the account in a session that began with Apple (`refresh_token`) or with another way to sign in."""
    client.force_login(user)
    if refresh_token:
        session = client.session
        session[APPLE_REFRESH_TOKEN_SESSION_KEY] = refresh_token
        session.save()
    return client.post(WEB_URL, {"confirmation": confirmation}, follow=True)


def delete_in_the_app(client, user, **data: object):
    return client.post(API_URL, {"confirmation": "test-password", **data}, content_type="application/json",
                       headers={"Authorization": f"Bearer {DeviceToken.issue(user)}"})


def exists(user) -> bool:
    return get_user_model().objects.filter(pk=user.pk).exists()


def sign_in_on_the_web(client) -> None:
    """Run Apple's web flow as a browser does: Apple's answer is a cross-site POST without our cookies."""
    state = parse_qs(urlparse(client.post(reverse("apple_login")).url).query)["state"][0]
    apple_form_post = Client()
    response = apple_form_post.post(reverse("apple_callback"), {"code": "web-code", "state": state})
    client.cookies["apple-login-session"] = apple_form_post.cookies["apple-login-session"].value
    client.get(response.url)


def test_the_web_revokes_the_token_of_the_web_sign_in_with_the_services_id(client, user, apple, identity_keys):
    sign_in_on_the_web(client)

    response = client.post(WEB_URL, {"confirmation": "test-password"}, follow=True)

    assert not exists(user)
    assert apple.revoked == [(SERVICES_ID, "refresh-of-web-code")]
    assert HINT not in response.content.decode()


def test_the_web_revokes_the_token_of_an_account_created_with_apple(client, apple, identity_keys):
    sign_in_on_the_web(client)
    client.post(reverse("socialaccount_signup"), {"email": "kai@example.com", "at_least_18": "on"})
    user = get_user_model().objects.get(email="kai@example.com")

    client.post(WEB_URL, {"confirmation": "kai@example.com"})

    assert not exists(user)
    assert apple.revoked == [(SERVICES_ID, "refresh-of-web-code")]


def test_the_web_token_is_kept_only_until_the_user_logs_out(client, user, apple, identity_keys):
    sign_in_on_the_web(client)
    assert "refresh-of-web-code" in client.session.values()
    assert "refresh-of-web-code" not in json.dumps(SocialAccount.objects.get().extra_data)

    client.post(reverse("account_logout"))

    assert not Session.objects.filter(session_key=client.session.session_key).exists()
    assert "refresh-of-web-code" not in [value for session in Session.objects.all()
                                         for value in session.get_decoded().values()]


def test_the_app_revokes_with_its_fresh_code_and_the_bundle_id(client, user, apple):
    connect_apple(user)

    response = delete_in_the_app(client, user, apple_authorization_code="fresh-code")

    assert response.status_code == 204
    assert not exists(user)
    assert apple.revoked == [(BUNDLE_ID, "refresh-of-fresh-code")]


@pytest.mark.parametrize("extra", [{}, {"apple_authorization_code": None}, {"apple_authorization_code": ["fresh-code"]}])
def test_the_app_without_a_usable_code_still_deletes_the_account(client, user, apple, extra):
    connect_apple(user)

    assert delete_in_the_app(client, user, **extra).status_code == 204
    assert not exists(user)
    assert apple.requests == []


def test_somebody_elses_code_revokes_nothing_of_theirs(client, user, apple):
    connect_apple(user)

    response = delete_in_the_app(client, user, apple_authorization_code="foreign-code")

    assert response.status_code == 204
    assert not exists(user)
    assert apple.requests == [TOKEN_URL]
    assert apple.revoked == []


@pytest.mark.parametrize("failure", [unreachable, lambda url: answer(503, None), lambda url: answer(400, {"error": "invalid_client"})])
def test_a_failure_at_apple_never_stops_the_deletion(client, user, apple, caplog, failure):
    connect_apple(user)
    apple.failure = failure

    with caplog.at_level(logging.WARNING):
        response = delete_on_the_web(client, user, refresh_token="web-refresh")

    assert not exists(user)
    assert "Your account has been deleted." in response.content.decode()
    assert HINT in response.content.decode()
    assert "Apple" in caplog.text
    for private in ("web-refresh", "apple-1", user.email, "PRIVATE KEY"):
        assert private not in caplog.text


def test_a_failure_at_apple_never_stops_the_deletion_in_the_app(client, user, apple, caplog):
    connect_apple(user)
    apple.failure = unreachable

    response = delete_in_the_app(client, user, apple_authorization_code="fresh-code")

    assert response.status_code == 204
    assert not exists(user)
    assert apple.requests == [TOKEN_URL]
    assert "fresh-code" not in caplog.text


def test_an_unusable_key_never_stops_the_deletion(client, user, apple, settings):
    connect_apple(user)
    settings.SOCIALACCOUNT_PROVIDERS["apple"]["APPS"][0]["settings"]["certificate_key"] = "broken"

    assert delete_in_the_app(client, user, apple_authorization_code="fresh-code").status_code == 204
    assert not exists(user)
    assert apple.requests == []


def test_the_web_points_to_apples_settings_without_a_token(client, user, apple):
    connect_apple(user)

    response = delete_on_the_web(client, user)

    assert not exists(user)
    assert HINT in response.content.decode()


def test_an_account_without_apple_asks_apple_nothing(client, user, apple):
    SocialAccount.objects.create(user=user, provider="google", uid="google-1", extra_data={})

    response = delete_on_the_web(client, user)

    assert not exists(user)
    assert apple.requests == []
    assert HINT not in response.content.decode()


def test_a_wrong_confirmation_revokes_and_deletes_nothing(client, user, apple):
    connect_apple(user)

    delete_on_the_web(client, user, "wrong", refresh_token="web-refresh")
    response = delete_in_the_app(client, user, confirmation="wrong", apple_authorization_code="fresh-code")

    assert response.status_code == 400
    assert exists(user)
    assert apple.requests == []
    assert "fresh-code" in apple.codes


@pytest.mark.django_db(transaction=True)
def test_apple_is_asked_after_the_deletion_is_committed(client, user, apple):
    connect_apple(user)
    seen = []
    apple.failure = lambda url: seen.append((connection.in_atomic_block, exists(user)))

    delete_on_the_web(client, user, refresh_token="web-refresh")

    assert seen == [(False, False)]
