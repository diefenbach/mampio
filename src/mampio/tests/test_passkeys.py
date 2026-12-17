"""Passkeys: adding one in the settings after confirming access, signing in with it, and its limits."""

import json
import re

import pytest
from allauth.mfa.models import Authenticator
from django.test import Client, override_settings
from django.urls import reverse

from mampio.tests.conftest import verified_user
from mampio.tests.language import browser_language
from mampio.tests.passkeys import SoftPasskey
from mampio.tests.test_registration import APPLE_PROVIDERS, GOOGLE_PROVIDERS

PASSWORD = "test-password"


@pytest.fixture(autouse=True)
def localhost(settings):
    """WebAuthn needs a domain as relying party ID; the dev server runs on localhost too."""
    settings.ALLOWED_HOSTS = ["localhost"]


def browser() -> Client:
    return Client(HTTP_HOST="localhost")


def signed_in_user_id(client: Client) -> str | None:
    return client.session.get("_auth_user_id")


def confirm_with_password(client: Client) -> None:
    response = client.post(reverse("account_reauthenticate"), {"password": PASSWORD})
    assert response.status_code == 302


def add_passkey(client: Client, passkey: SoftPasskey, name: str = "Laptop"):
    page = client.get(reverse("mfa_add_webauthn"))
    assert page.status_code == 200
    credential = passkey.register(page.context["js_data"]["creation_options"])
    return client.post(
        reverse("mfa_add_webauthn"),
        {"name": name, "passwordless": "on", "credential": json.dumps(credential)},
    )


def sign_in_with_passkey(client: Client, passkey: SoftPasskey):
    options = client.get(reverse("mfa_login_webauthn"), HTTP_ACCEPT="application/json").json()
    credential = passkey.sign_in(options["request_options"])
    return client.post(reverse("mfa_login_webauthn"), {"credential": json.dumps(credential)})


@pytest.fixture
def user_with_passkey(db):
    user = verified_user("kai@example.com", PASSWORD)
    passkey = SoftPasskey()
    client = browser()
    client.force_login(user)
    confirm_with_password(client)
    response = add_passkey(client, passkey)
    assert response.status_code == 302
    return user, passkey


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS | APPLE_PROVIDERS)
def test_login_page_offers_passkeys_below_google_and_apple():
    content = browser().get(reverse("account_login")).content.decode()

    passkey_button = content.index('id="passkey_login"')
    assert content.index("Continue with Apple") < passkey_button
    assert content.index("Continue with Google") < passkey_button
    # Shaped like Google's button, with the hint as small text below it rather than inside.
    button = re.search(r'<button([^>]*id="passkey_login"[^>]*)>(.*?)</button>', content, re.DOTALL)
    assert 'class="btn btn-outline-secondary"' in button.group(1)
    assert "Sign in with a passkey" in button.group(2)
    assert "Face ID" not in button.group(2)
    assert "Face ID, fingerprint or device lock" in content
    # The browser offers saved passkeys in the email field's autofill.
    assert re.search(r'<input[^>]*name="login"[^>]*autocomplete="username webauthn"', content)
    assert 'id="mfa_login"' in content
    assert "mampio/passkey-autofill.js" in content


@pytest.mark.django_db
def test_adding_a_passkey_asks_for_the_password_first():
    user = verified_user("kai@example.com", PASSWORD)
    client = browser()
    client.force_login(user)

    response = client.get(reverse("mfa_add_webauthn"))

    assert response.status_code == 302
    assert response.url.startswith(reverse("account_reauthenticate"))
    wrong = client.post(reverse("account_reauthenticate"), {"password": "wrong-password"})
    assert wrong.status_code == 200
    assert client.get(reverse("mfa_add_webauthn")).status_code == 302


@pytest.mark.django_db
def test_a_passkey_added_in_the_settings_signs_in_without_a_password(user_with_passkey):
    user, passkey = user_with_passkey
    stored = Authenticator.objects.get(user=user, type=Authenticator.Type.WEBAUTHN)
    assert stored.wrap().name == "Laptop"

    client = browser()
    response = sign_in_with_passkey(client, passkey)

    assert response.status_code == 302
    assert response.url == reverse("mampio:home")
    assert signed_in_user_id(client) == str(user.pk)


@pytest.mark.django_db
def test_after_adding_a_passkey_the_settings_list_it():
    user = verified_user("kai@example.com", PASSWORD)
    client = browser()
    client.force_login(user)
    confirm_with_password(client)

    # Mampio uses passkeys only to sign in, so every new key must work without a password.
    page = client.get(reverse("mfa_add_webauthn")).content.decode()
    assert re.search(r'<input type="checkbox" name="passwordless"[^>]*checked hidden>', page)
    response = add_passkey(client, SoftPasskey(), name="iPhone")
    listing = client.get(response.url, follow=True)

    assert listing.request["PATH_INFO"] == reverse("mfa_list_webauthn")
    assert "iPhone" in listing.content.decode()


@pytest.mark.django_db
def test_a_passkey_does_not_become_a_second_factor_for_the_password(user_with_passkey):
    user, _passkey = user_with_passkey
    client = browser()

    response = client.post(reverse("account_login"), {"login": "kai@example.com", "password": PASSWORD})

    assert response.status_code == 302
    assert response.url == reverse("mampio:home")
    assert signed_in_user_id(client) == str(user.pk)


@pytest.mark.django_db
def test_an_unknown_passkey_does_not_sign_in(user_with_passkey):
    client = browser()

    response = sign_in_with_passkey(client, SoftPasskey())

    assert response.status_code == 302
    assert response.url == reverse("account_login")
    assert signed_in_user_id(client) is None


@pytest.mark.django_db
def test_a_passkey_without_user_verification_is_refused():
    user = verified_user("kai@example.com", PASSWORD)
    client = browser()
    client.force_login(user)
    confirm_with_password(client)

    response = add_passkey(client, SoftPasskey(user_verified=False))

    assert response.status_code == 200
    assert not Authenticator.objects.filter(user=user).exists()


@pytest.mark.django_db
def test_a_user_without_password_confirms_access_with_an_emailed_code(mailoutbox):
    user = verified_user("kai@example.com", PASSWORD)
    user.set_unusable_password()
    user.save()
    client = browser()
    client.force_login(user)

    response = client.get(reverse("mfa_add_webauthn"), follow=True)
    assert response.request["PATH_INFO"] == reverse("account_request_reauthentication_code")
    assert "We send a sign-in code to kai@example.com." in response.content.decode()
    assert "<select" not in response.content.decode()
    response = client.post(
        response.request["PATH_INFO"] + "?next=" + reverse("mfa_add_webauthn"), {"recipient": "kai@example.com"}
    )
    assert response.status_code == 302
    code = re.search(r"^\s*([A-Z0-9-]{6,})\s*$", mailoutbox[0].body, re.MULTILINE).group(1)
    assert client.post(response.url, {"code": "WRONG1"}).status_code == 200
    assert client.get(reverse("mfa_add_webauthn")).status_code == 302

    client.post(response.url, {"code": code})

    assert add_passkey(client, SoftPasskey()).status_code == 302
    assert Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN).exists()


@pytest.mark.django_db
def test_nobody_can_remove_another_users_passkey(user_with_passkey):
    _user, _passkey = user_with_passkey
    stored = Authenticator.objects.get()
    intruder = verified_user("other@example.com", PASSWORD)
    client = browser()
    client.force_login(intruder)
    confirm_with_password(client)

    url = reverse("mfa_remove_webauthn", kwargs={"pk": stored.pk})

    assert client.get(url).status_code == 404
    assert client.post(url).status_code == 404
    assert Authenticator.objects.filter(pk=stored.pk).exists()


@pytest.mark.django_db
def test_the_owner_removes_a_passkey_and_it_no_longer_signs_in(user_with_passkey):
    user, passkey = user_with_passkey
    stored = Authenticator.objects.get()
    client = browser()
    client.force_login(user)
    confirm_with_password(client)

    confirmation = client.get(reverse("mfa_remove_webauthn", kwargs={"pk": stored.pk})).content.decode()
    assert "Remove the passkey “Laptop”? You can no longer sign in with it." in confirmation

    response = client.post(reverse("mfa_remove_webauthn", kwargs={"pk": stored.pk}), follow=True)

    assert "Passkey removed." in response.content.decode()
    assert not Authenticator.objects.exists()
    other_browser = browser()
    sign_in_with_passkey(other_browser, passkey)
    assert signed_in_user_id(other_browser) is None


@pytest.mark.django_db
def test_the_owner_renames_a_passkey(user_with_passkey):
    user, _passkey = user_with_passkey
    stored = Authenticator.objects.get()
    client = browser()
    client.force_login(user)
    confirm_with_password(client)
    url = reverse("mfa_edit_webauthn", kwargs={"pk": stored.pk})
    assert "Rename passkey" in client.get(url).content.decode()

    response = client.post(url, {"name": "Work laptop"}, follow=True)

    assert "Work laptop" in response.content.decode()
    stored.refresh_from_db()
    assert stored.wrap().name == "Work laptop"


@pytest.mark.django_db
def test_german_passkey_pages_say_du():
    user = verified_user("kai@example.com", PASSWORD)
    client = browser()
    with browser_language(client, "de"):
        login = client.get(reverse("account_login")).content.decode()
        client.force_login(user)
        confirm = client.get(reverse("account_reauthenticate")).content.decode()
        settings_page = client.get(reverse("mampio:settings")).content.decode()

    assert "Mit Passkey anmelden" in login
    assert "Face ID, Fingerabdruck oder Gerätesperre" in login
    assert "Bitte bestätige zum Schutz deines Kontos, dass du es bist." in confirm
    assert "Gib dein Passwort ein:" in confirm
    assert not re.search(r"\b(Sie|Ihr|Ihre)\b", re.sub(r"<[^>]+>", " ", confirm))
    assert "Anmeldung</h2>" in settings_page
