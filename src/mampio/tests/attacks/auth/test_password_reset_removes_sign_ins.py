"""A password reset takes away every other way into the account that an attacker may have added, and always leaves the
new password as one."""

import re

import pytest
from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from django.test import Client
from django.urls import reverse

from mampio.tests.conftest import sign_in_with_password, verified_user
from mampio.tests.language import browser_language
from mampio.tests.passkeys import SoftPasskey
from mampio.tests.test_passkeys import add_passkey, browser, confirm_with_password, sign_in_with_passkey, signed_in_user_id
from mampio.tests.test_registration import GOOGLE_PROVIDERS, complete_google_login

pytestmark = pytest.mark.django_db

NEW_PASSWORD = "a-new-long-password-7"


@pytest.fixture(autouse=True)
def localhost(settings):
    """WebAuthn needs a domain as relying party ID."""
    settings.ALLOWED_HOSTS = ["localhost"]
    settings.SOCIALACCOUNT_PROVIDERS = GOOGLE_PROVIDERS


def reset_password(client: Client, email: str, mailoutbox):
    """Reset the password through the mailed link; returns the page the user ends up on."""
    client.post(reverse("account_reset_password"), {"email": email})
    link = re.search(r"http://localhost(/accounts/password/reset/key/\S+)", mailoutbox[-1].body).group(1)
    form_url = client.get(link).url
    return client.post(form_url, {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD}, follow=True)


def test_an_attackers_passkey_and_google_account_no_longer_sign_in(user, mailoutbox, mocker):
    attacker, passkey = browser(), SoftPasskey()
    attacker.force_login(user)
    confirm_with_password(attacker)
    add_passkey(attacker, passkey)
    assert signed_in_user_id(attacker) == str(user.pk)
    SocialAccount.objects.create(user=user, provider="google", uid="attacker")
    claims = {"sub": "attacker", "email": "attacker@gmail.com", "email_verified": True}

    reset_password(browser(), user.email, mailoutbox)

    with_passkey, with_google = browser(), browser()
    sign_in_with_passkey(with_passkey, passkey)
    complete_google_login(with_google, mocker, claims)
    assert signed_in_user_id(with_passkey) is None
    assert signed_in_user_id(with_google) is None


def test_the_new_password_signs_in_after_the_reset_of_an_account_that_had_only_google(user, mailoutbox):
    user.set_unusable_password()
    user.save()
    SocialAccount.objects.create(user=user, provider="google", uid="mine")

    reset_password(browser(), user.email, mailoutbox)

    client = browser()
    sign_in_with_password(client, user, NEW_PASSWORD)
    assert signed_in_user_id(client) == str(user.pk)


def test_the_owners_own_google_account_connects_again_by_itself(user, mailoutbox, mocker):
    SocialAccount.objects.create(user=user, provider="google", uid="mine")
    reset_password(browser(), user.email, mailoutbox)

    client = browser()
    complete_google_login(client, mocker, {"sub": "mine", "email": user.email, "email_verified": True})

    assert signed_in_user_id(client) == str(user.pk)


def test_an_attackers_unconfirmed_address_is_removed_and_its_link_is_dead(user, mailoutbox):
    pending = EmailAddress.objects.create(user=user, email="attacker@example.com", verified=False)
    link = reverse("account_confirm_email", args=[EmailConfirmationHMAC(pending).key])

    reset_password(browser(), user.email, mailoutbox)
    browser().post(link)

    assert list(EmailAddress.objects.filter(user=user).values_list("email", "verified")) == [(user.email, True)]


def test_an_account_whose_only_address_is_unconfirmed_keeps_it(user, mailoutbox):
    EmailAddress.objects.filter(user=user).update(verified=False)

    reset_password(browser(), user.email, mailoutbox)

    assert EmailAddress.objects.filter(user=user, email=user.email).exists()


def test_other_users_keep_their_sign_ins(user, mailoutbox):
    other = verified_user("other@example.com")
    SocialAccount.objects.create(user=other, provider="google", uid="theirs")
    Authenticator.objects.create(user=other, type=Authenticator.Type.WEBAUTHN, data={})

    reset_password(browser(), user.email, mailoutbox)

    assert SocialAccount.objects.filter(user=other).exists()
    assert Authenticator.objects.filter(user=other).exists()


def test_changing_the_password_while_signed_in_keeps_them(user):
    """Whoever changes it knows the old password; only a reset is what people do after a break-in."""
    SocialAccount.objects.create(user=user, provider="google", uid="mine")
    client = browser()
    client.force_login(user)

    client.post(
        reverse("account_change_password"),
        {"oldpassword": "test-password", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
    )

    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert SocialAccount.objects.filter(user=user).exists()


@pytest.mark.parametrize(
    ("language", "told"),
    [
        ("en", "Passkeys and connected Google or Apple accounts have been removed"),
        ("de", "Passkeys und verbundene Google- oder Apple-Konten wurden entfernt"),
    ],
)
@pytest.mark.parametrize("had_google", [True, False])
def test_the_user_is_told_when_something_was_removed(user, mailoutbox, language, told, had_google):
    if had_google:
        SocialAccount.objects.create(user=user, provider="google", uid="mine")
    client = browser()

    with browser_language(client, language):
        page = reset_password(client, user.email, mailoutbox).content.decode()

    assert (told in page) is had_google
