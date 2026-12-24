"""Changing the password from the settings, and setting a first one for an account that signs in with Google, Apple or
a passkey only."""

import re

import pytest
from allauth.socialaccount.models import SocialAccount
from django.test import Client, override_settings
from django.urls import reverse

from mampio.tests.language import browser_language
from mampio.tests.test_registration import GOOGLE_PROVIDERS, complete_google_login

pytestmark = pytest.mark.django_db

OLD_PASSWORD = "test-password"
NEW_PASSWORD = "Another-pass-7"


@pytest.fixture
def google_only_user(user):
    user.set_unusable_password()
    user.save()
    SocialAccount.objects.create(user=user, provider="google", uid="google-kai")
    return user


def sign_in(client, user, password):
    client.post(reverse("account_login"), {"login": user.email, "password": password})
    return "_auth_user_id" in client.session


def account_links(client):
    """The links of the settings' account section, by address."""
    content = client.get(reverse("mampio:settings")).content.decode()
    section = re.search(r'<section[^>]*id="settings-account".*?</section>', content, re.DOTALL)
    assert section
    return dict(re.findall(r'<a href="([^"]+)">([^<]+)</a>', section.group(0)))


@pytest.mark.parametrize(("language", "label"), [("en", "Change password"), ("de", "Passwort ändern")])
def test_the_settings_lead_to_changing_the_password(client, user, language, label):
    client.force_login(user)

    with browser_language(client, language):
        links = account_links(client)
        page = client.get(reverse("account_change_password")).content.decode()

    assert links[reverse("account_change_password")] == label
    assert reverse("account_set_password") not in links
    assert f"{label}</h1>" in page
    assert f'href="{reverse("mampio:settings")}"' in page


@pytest.mark.parametrize(("language", "label"), [("en", "Set password"), ("de", "Passwort festlegen")])
@override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS)
def test_the_settings_lead_to_setting_a_first_password(client, mocker, google_only_user, language, label):
    claims = {"sub": "google-kai", "email": google_only_user.email, "email_verified": True}
    complete_google_login(client, mocker, claims)

    with browser_language(client, language):
        links = account_links(client)
        page = client.get(reverse("account_set_password")).content.decode()

    assert links[reverse("account_set_password")] == label
    assert reverse("account_change_password") not in links
    assert f"{label}</h1>" in page
    assert f'href="{reverse("mampio:settings")}"' in page


def test_after_a_change_only_the_new_password_signs_in(client, user):
    assert sign_in(client, user, OLD_PASSWORD)

    client.post(
        reverse("account_change_password"),
        {"oldpassword": OLD_PASSWORD, "password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
    )

    assert not sign_in(Client(), user, OLD_PASSWORD)
    assert sign_in(Client(), user, NEW_PASSWORD)


def test_the_password_stays_without_the_current_one(client, user):
    sign_in(client, user, OLD_PASSWORD)

    response = client.post(
        reverse("account_change_password"),
        {"oldpassword": "wrong", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
    )

    assert "oldpassword" in response.context["form"].errors
    assert sign_in(Client(), user, OLD_PASSWORD)


@override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS)
def test_a_google_only_account_can_set_a_password(client, mocker, google_only_user):
    claims = {"sub": "google-kai", "email": google_only_user.email, "email_verified": True}
    complete_google_login(client, mocker, claims)

    client.post(reverse("account_set_password"), {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD})

    assert sign_in(Client(), google_only_user, NEW_PASSWORD)


@pytest.mark.parametrize(
    ("language", "subject", "text"),
    [
        ("en", "Password Changed", "Your password has been changed."),
        ("de", "Passwort geändert", "Dein Passwort wurde geändert."),
    ],
)
def test_the_account_is_told_by_mail_about_a_changed_password(client, mailoutbox, user, language, subject, text):
    sign_in(client, user, OLD_PASSWORD)

    with browser_language(client, language):
        client.post(
            reverse("account_change_password"),
            {"oldpassword": OLD_PASSWORD, "password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
        )

    [notice] = mailoutbox
    assert notice.to == [user.email]
    assert notice.subject == f"[Mampio] {subject}"
    assert text in notice.body
    assert not re.search(r"\b(Sie|Ihr|Ihre|Ihrem)\b", notice.body)


def test_the_account_is_told_by_mail_about_a_reset_password(client, mailoutbox, user):
    client.post(reverse("account_reset_password"), {"email": user.email})
    [link] = re.findall(r"https?://[^/\s]+(/\S+/password/reset/key/\S+)", mailoutbox[0].body)
    mailoutbox.clear()

    form_page = client.get(link)
    client.post(form_page.url, {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD})

    [notice] = mailoutbox
    assert notice.to == [user.email]
    assert notice.subject == "[Mampio] Your password was reset"
    assert "Your password has been reset." in notice.body
