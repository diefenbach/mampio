"""The settings' sign-in section (passkeys, connected Google and Apple accounts, signed-in app devices) and the page
of connected accounts."""

import re

import pytest
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from django.test import Client, override_settings
from django.urls import reverse

from accounts.models import DeviceToken
from mampio.tests.conftest import sign_in_with_password
from mampio.tests.language import browser_language
from mampio.tests.test_registration import APPLE_PROVIDERS, GOOGLE_PROVIDERS

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("providers")]
CONNECTIONS = reverse("socialaccount_connections")


@pytest.fixture
def providers():
    with override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS | APPLE_PROVIDERS):
        yield


def connect(user, provider: str, uid: str) -> SocialAccount:
    return SocialAccount.objects.create(user=user, provider=provider, uid=uid, extra_data={"email": user.email})


def sign_in_section(content: str) -> str:
    return re.search(r'<section[^>]*id="settings-sign-in".*?</section>', content, re.DOTALL).group(0)


def test_sign_in_section_shows_the_users_connections_and_passkeys(client, user, other_user):
    connect(user, "google", "google-kai")
    connect(other_user, "apple", "apple-other")
    laptop = Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={"name": "Laptop"})
    iphone = Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={"name": "iPhone"})
    foreign = Authenticator.objects.create(user=other_user, type=Authenticator.Type.WEBAUTHN, data={"name": "Tablet"})
    client.force_login(user)

    section = sign_in_section(client.get(reverse("mampio:settings")).content.decode())

    assert "bi-google" in section
    assert "bi-apple" not in section
    assert f'href="{CONNECTIONS}"' in section
    # Each passkey can be removed right here, e.g. when a phone is lost.
    for passkey in (laptop, iphone):
        assert passkey.data["name"] in section
        assert f'href="{reverse("mfa_remove_webauthn", kwargs={"pk": passkey.pk})}"' in section
    assert "Tablet" not in section
    assert reverse("mfa_remove_webauthn", kwargs={"pk": foreign.pk}) not in section
    # Adding one is a small link; the home page's hint and the quiet upgrade are the main ways.
    add = re.search(rf'<a[^>]*href="{reverse("mfa_add_webauthn")}"[^>]*>', section).group(0)
    assert "btn" not in add


def test_sign_in_section_without_connections_or_passkeys(client, user):
    client.force_login(user)

    section = sign_in_section(client.get(reverse("mampio:settings")).content.decode())

    assert "No Google or Apple account connected." in section
    assert "No passkeys yet." in section


def test_connections_page_has_a_remove_button_per_account(client, user):
    google = connect(user, "google", "google-kai")
    apple = connect(user, "apple", "apple-kai")
    client.force_login(user)

    content = client.get(CONNECTIONS).content.decode()

    for account in (google, apple):
        form = re.search(rf'<form[^>]*>(?:(?!</form>).)*value="{account.pk}"(?:(?!</form>).)*</form>', content, re.DOTALL)
        assert form, f"no own form for {account.provider}"
        assert 'name="account" value="%s"' % account.pk in form.group(0)
        assert 'type="radio"' not in form.group(0)
    assert 'type="radio"' not in content


def test_removing_one_connection_keeps_the_other(client, user):
    google = connect(user, "google", "google-kai")
    apple = connect(user, "apple", "apple-kai")
    sign_in_with_password(client, user)

    response = client.post(CONNECTIONS, {"account": google.pk})

    assert response.status_code == 302
    assert list(SocialAccount.objects.filter(user=user)) == [apple]


def test_another_users_connection_cannot_be_removed(client, user, other_user):
    foreign = connect(other_user, "google", "google-other")
    client.force_login(user)

    response = client.post(CONNECTIONS, {"account": foreign.pk})

    assert response.status_code == 200
    assert SocialAccount.objects.filter(pk=foreign.pk).exists()


def test_the_only_way_to_sign_in_cannot_be_removed(client, user):
    user.set_unusable_password()
    user.save()
    google = connect(user, "google", "google-kai")
    client.force_login(user)

    response = client.post(CONNECTIONS, {"account": google.pk})

    assert response.status_code == 200
    assert "Your account has no password set up." in response.content.decode()
    assert SocialAccount.objects.filter(pk=google.pk).exists()


# The app devices signed in with their own access token (docs/adr/0012-native-app-sync-and-device-tokens.md).


def test_sign_in_section_lists_the_users_app_devices(client, user, other_user):
    DeviceToken.issue(user, "Kai's iPhone")
    DeviceToken.issue(user)
    DeviceToken.issue(other_user, "Their iPad")
    client.force_login(user)

    section = sign_in_section(client.get(reverse("mampio:settings")).content.decode())

    assert "Kai&#x27;s iPhone" in section
    assert "Unnamed device" in section
    assert "Their iPad" not in section


def test_sign_in_section_without_app_devices(client, user):
    client.force_login(user)

    section = sign_in_section(client.get(reverse("mampio:settings")).content.decode())

    assert "No app signed in." in section


def test_signing_out_a_device_stops_its_token_only(client, user):
    lost = DeviceToken.issue(user, "Lost phone")
    kept = DeviceToken.issue(user, "Tablet")
    lost_id = DeviceToken.objects.get(name="Lost phone").pk
    client.force_login(user)

    response = client.post(reverse("mampio:settings-device-sign-out", args=[lost_id]))

    assert response.status_code == 302
    assert response.url == f"{reverse('mampio:settings')}#settings-sign-in"
    api = Client()
    assert api.get("/api/v1/shopping-lists/", headers={"Authorization": f"Bearer {lost}"}).status_code == 401
    assert api.get("/api/v1/shopping-lists/", headers={"Authorization": f"Bearer {kept}"}).status_code == 200
    section = sign_in_section(client.get(reverse("mampio:settings")).content.decode())
    assert "Lost phone" not in section


def test_another_users_device_cannot_be_signed_out(client, user, other_user):
    DeviceToken.issue(other_user, "Their iPad")
    client.force_login(user)

    response = client.post(reverse("mampio:settings-device-sign-out", args=[DeviceToken.objects.get().pk]))

    assert response.status_code == 404
    assert DeviceToken.objects.filter(name="Their iPad").exists()


def test_signing_out_a_device_needs_a_post_and_a_login(client, user):
    DeviceToken.issue(user, "iPhone")
    url = reverse("mampio:settings-device-sign-out", args=[DeviceToken.objects.get().pk])

    assert client.post(url).status_code == 302
    client.force_login(user)
    assert client.get(url).status_code == 405
    assert DeviceToken.objects.exists()


def test_the_app_devices_are_listed_in_german(client, user):
    DeviceToken.issue(user)
    client.force_login(user)

    with browser_language(client, "de"):
        section = sign_in_section(client.get(reverse("mampio:settings")).content.decode())

    assert "Angemeldete Apps" in section
    assert "Unbenanntes Gerät" in section
    assert 'aria-label="Unbenanntes Gerät abmelden"' in section
