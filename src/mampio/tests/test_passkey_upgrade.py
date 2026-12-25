"""Adding a passkey in one step: silently right after a password sign-in, or with one click on the home page's hint.

Both use the passkey endpoint, which only works shortly after signing in and only while the user has no passkey.
"""

import json

import pytest
from allauth.mfa.models import Authenticator
from django.test import Client
from django.urls import reverse, reverse_lazy

from mampio.tests.conftest import verified_user
from mampio.tests.passkeys import SoftPasskey

PASSWORD = "test-password"
CREATE = reverse_lazy("mampio:passkey-create")
UPGRADE = "data-passkey-upgrade"
JSON = {"HTTP_ACCEPT": "application/json"}


@pytest.fixture(autouse=True)
def localhost(settings):
    """WebAuthn needs a domain as relying party ID."""
    settings.ALLOWED_HOSTS = ["localhost"]


@pytest.fixture
def account(db):
    return verified_user("kai@example.com", PASSWORD)


def browser() -> Client:
    return Client(HTTP_HOST="localhost")


def sign_in_with_password(client: Client) -> None:
    response = client.post(reverse("account_login"), {"login": "kai@example.com", "password": PASSWORD})
    assert response.status_code == 302


def post_credential(client: Client, credential: dict):
    return client.post(CREATE, json.dumps({"credential": credential}), content_type="application/json", **JSON)


def age_sign_in(client: Client, seconds: int) -> None:
    """Move every authentication record of the session `seconds` into the past."""
    session = client.session
    for record in session["account_authentication_methods"]:
        record["at"] -= seconds
    session.save()


def test_password_sign_in_offers_the_silent_upgrade_once(account):
    client = browser()
    sign_in_with_password(client)

    assert UPGRADE in client.get(reverse("mampio:home")).content.decode()
    options = client.get(CREATE, **JSON)

    assert options.status_code == 200
    assert options.json()["creation_options"]["publicKey"]["authenticatorSelection"]["residentKey"] == "required"
    assert UPGRADE not in client.get(reverse("mampio:home")).content.decode()


def test_the_silent_upgrade_is_offered_only_while_the_sign_in_is_recent(account):
    client = browser()
    sign_in_with_password(client)
    age_sign_in(client, 301)

    assert UPGRADE not in client.get(reverse("mampio:home")).content.decode()


def test_no_silent_upgrade_without_a_password_sign_in(account):
    client = browser()
    client.force_login(account)

    assert UPGRADE not in client.get(reverse("mampio:home")).content.decode()


def test_a_passkey_made_right_after_signing_in_is_stored(account):
    client = browser()
    sign_in_with_password(client)
    passkey = SoftPasskey()
    options = client.get(CREATE, **JSON).json()

    response = post_credential(client, passkey.register(options["creation_options"]))

    assert response.status_code == 201
    stored = Authenticator.objects.get(user=account, type=Authenticator.Type.WEBAUTHN)
    assert response.json() == {"name": stored.wrap().name}
    other_browser = browser()
    options = other_browser.get(reverse("mfa_login_webauthn"), **JSON).json()
    other_browser.post(
        reverse("mfa_login_webauthn"), {"credential": json.dumps(passkey.sign_in(options["request_options"]))}
    )
    assert other_browser.session.get("_auth_user_id") == str(account.pk)


def test_right_after_signing_in_the_add_page_does_not_ask_for_the_password_again(account):
    client = browser()
    sign_in_with_password(client)

    assert client.get(reverse("mfa_add_webauthn")).status_code == 200


def test_an_older_sign_in_must_confirm_access_first(account):
    client = browser()
    sign_in_with_password(client)
    client.get(CREATE, **JSON)
    age_sign_in(client, 301)

    options = client.get(CREATE, **JSON)
    stored = post_credential(client, SoftPasskey().register({"publicKey": {"user": {"id": "AA"}, "challenge": "AA"}}))

    assert options.status_code == 403
    assert options.json() == {"reauthenticate": reverse("mfa_add_webauthn")}
    assert stored.status_code == 403
    assert not Authenticator.objects.exists()
    assert client.get(reverse("mfa_add_webauthn")).status_code == 302


def test_a_session_without_a_recorded_sign_in_must_confirm_access_first(account):
    client = browser()
    client.force_login(account)

    assert client.get(CREATE, **JSON).status_code == 403


def test_users_with_a_passkey_get_no_second_one_this_way(account):
    Authenticator.objects.create(user=account, type=Authenticator.Type.WEBAUTHN, data={"name": "Laptop"})
    client = browser()
    sign_in_with_password(client)

    assert UPGRADE not in client.get(reverse("mampio:home")).content.decode()
    assert client.get(CREATE, **JSON).status_code == 409
    assert Authenticator.objects.count() == 1


def test_an_invalid_credential_is_refused(account):
    client = browser()
    sign_in_with_password(client)
    options = client.get(CREATE, **JSON).json()
    credential = SoftPasskey(user_verified=False).register(options["creation_options"])

    response = post_credential(client, credential)

    assert response.status_code == 400
    assert not Authenticator.objects.exists()
    assert post_credential(client, {"type": "public-key"}).status_code == 400
    assert client.post(CREATE, "not json", content_type="application/json").status_code == 400


def test_the_endpoint_needs_a_signed_in_user(account):
    client = browser()

    assert client.get(CREATE, **JSON).status_code == 302
    assert client.post(CREATE, "{}", content_type="application/json").status_code == 302


def test_the_home_hint_adds_the_passkey_in_one_click(account):
    client = browser()
    client.force_login(account)

    content = client.get(reverse("mampio:home")).content.decode()

    assert f'data-passkey-add="{CREATE}"' in content
    # Where the browser cannot do it on the page, or the sign-in is older, the add page takes over.
    assert f'href="{reverse("mfa_add_webauthn")}"' in content
