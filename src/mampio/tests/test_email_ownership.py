"""An email address counts as someone's only once they confirmed it: an address an attacker merely added to their own
account neither catches its owner's sign-in or password reset, nor keeps the owner from signing up."""

import re
from urllib.parse import urlparse

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from rest_framework.authtoken.models import Token

from accounts.models import DeviceToken
from mampio.models import ShoppingList
from mampio.tests.conftest import verified_user
from mampio.tests.test_app_auth import (
    api_get,
    app_post,
    google_app,  # noqa: F401  (fixture)
    id_token,
    identity_keys,  # noqa: F401  (fixture)
    list_titles,
    provider_sign_in,
    provider_sign_up,
)
from mampio.tests.test_registration import (
    APPLE_PROVIDERS,
    GOOGLE_PROVIDERS,
    complete_apple_login,
    complete_google_login,
    confirm_age,
    confirmation_link,
    signup,
)

pytestmark = pytest.mark.django_db

VICTIM = "victim@gmail.com"
ATTACKER = "attacker@example.com"
VICTIM_CLAIMS = {"sub": "victim-1", "email": VICTIM, "email_verified": True}
NEW_PASSWORD = "Victims-new-pass-7"


def some_time_later(mailoutbox):
    """Let the limit of one confirmation mail per address every few minutes run out, and empty the mailbox."""
    cache.clear()
    mailoutbox.clear()


@pytest.fixture(autouse=True)
def providers(settings):
    settings.SOCIALACCOUNT_PROVIDERS = GOOGLE_PROVIDERS | APPLE_PROVIDERS


@pytest.fixture
def attacker(mailoutbox):
    """An attacker with a confirmed account and an API token, who added the victim's address on the email page."""
    user = verified_user(ATTACKER)
    Token.objects.create(user=user)
    browser = Client()
    browser.post(reverse("account_login"), {"login": ATTACKER, "password": "test-password"})
    browser.post(reverse("account_email"), {"action_add": "", "email": VICTIM})
    assert not EmailAddress.objects.get(user=user, email=VICTIM).verified
    some_time_later(mailoutbox)
    return user


def assert_victim_has_an_own_account(attacker):
    """The victim's account is separate from the attacker's, whose API token does not see the victim's list."""
    victim = get_user_model().objects.get(email=VICTIM)
    assert victim != attacker
    assert EmailAddress.objects.get(user=victim, email=VICTIM).verified
    assert not SocialAccount.objects.filter(user=attacker, uid="victim-1").exists()
    ShoppingList.objects.create(user=victim, title="Private")
    assert list_titles(api_get(Client(), Token.objects.get(user=attacker).key)) == []
    attacker.refresh_from_db()
    assert attacker.check_password("test-password")


@pytest.mark.parametrize("complete_login", [complete_google_login, complete_apple_login])
def test_first_social_sign_in_does_not_land_in_the_account_that_added_the_address(
    client, mocker, attacker, complete_login
):
    response = complete_login(client, mocker, VICTIM_CLAIMS)
    assert response.url == reverse("socialaccount_signup")

    without_age = client.post(reverse("socialaccount_signup"), {"email": VICTIM})
    assert "at_least_18" in without_age.context["form"].errors
    assert not get_user_model().objects.filter(email=VICTIM).exists()

    assert confirm_age(client, VICTIM).url == reverse("mampio:home")
    assert_victim_has_an_own_account(attacker)
    client.logout()
    assert complete_login(client, mocker, VICTIM_CLAIMS).url == reverse("mampio:home")
    assert client.session["_auth_user_id"] == str(get_user_model().objects.get(email=VICTIM).pk)


def test_first_google_sign_in_in_the_app_does_not_land_in_the_account_that_added_the_address(
    attacker, google_app, identity_keys  # noqa: F811
):
    token = id_token(
        issuer="https://accounts.google.com", audience="ios.apps.googleusercontent.com", email=VICTIM,
        subject="victim-1",
    )

    pending = provider_sign_in("google", "ios.apps.googleusercontent.com", token)
    assert pending.status_code == 401
    without_age = provider_sign_up(pending, {"email": VICTIM})
    assert [error["param"] for error in without_age.json()["errors"]] == ["at_least_18"]
    response = provider_sign_up(pending, {"email": VICTIM, "at_least_18": True})

    assert response.status_code == 200, response.content
    assert_victim_has_an_own_account(attacker)


def test_an_address_typed_into_the_social_sign_up_form_is_no_trap_either(mocker):
    attackers_browser = Client()
    complete_google_login(
        attackers_browser, mocker, {"sub": "attacker-1", "email": ATTACKER, "email_verified": True}
    )
    confirm_age(attackers_browser, VICTIM)
    attacker = get_user_model().objects.get(socialaccount__uid="attacker-1")
    assert not EmailAddress.objects.get(user=attacker, email=VICTIM).verified

    victims_browser = Client()
    response = complete_google_login(victims_browser, mocker, VICTIM_CLAIMS)

    assert response.url == reverse("socialaccount_signup")
    confirm_age(victims_browser, VICTIM)
    assert get_user_model().objects.get(email=VICTIM) != attacker
    assert not SocialAccount.objects.filter(user=attacker, uid="victim-1").exists()


@pytest.mark.parametrize("from_the_app", [False, True])
def test_password_reset_for_an_unconfirmed_address_sends_no_reset_link(client, mailoutbox, attacker, from_the_app):
    if from_the_app:
        response = app_post(client, "/auth/password/request", {"email": VICTIM})
        assert response.status_code == 200
    else:
        response = client.post(reverse("account_reset_password"), {"email": VICTIM})
        assert response.url == reverse("account_reset_password_done")

    # The same mail as for an address without any account.
    [message] = mailoutbox
    assert message.to == [VICTIM]
    assert "/password/reset/key/" not in message.body
    assert reverse("account_signup") in message.body


def test_the_owner_can_sign_up_by_email_and_reset_only_their_own_password(client, mailoutbox, attacker):
    signup(client, email=VICTIM)
    [message] = mailoutbox
    client.post(confirmation_link(message))
    assert_victim_has_an_own_account(attacker)

    mailoutbox.clear()
    reset = Client()
    reset.post(reverse("account_reset_password"), {"email": VICTIM})
    [message] = mailoutbox
    [link] = re.findall(r"https?://\S+/password/reset/key/\S+", message.body)
    form_page = reset.get(urlparse(link).path)
    reset.post(form_page.url, {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD})

    assert get_user_model().objects.get(email=VICTIM).check_password(NEW_PASSWORD)
    attacker.refresh_from_db()
    assert attacker.check_password("test-password")


@pytest.mark.parametrize("complete_login", [complete_google_login, complete_apple_login])
def test_signing_up_with_someone_elses_address_gives_no_way_in_after_they_sign_in(
    client, mocker, mailoutbox, attacker, complete_login
):
    password = "Attackers-pass-7"
    signup(Client(), email=VICTIM, password=password)
    unfinished = get_user_model().objects.get(email=VICTIM)
    some_time_later(mailoutbox)

    complete_login(client, mocker, VICTIM_CLAIMS)
    [confirmation] = [message for message in mailoutbox if "/confirm-email/" in message.body]
    client.post(confirmation_link(confirmation))
    assert complete_login(client, mocker, VICTIM_CLAIMS).url == reverse("mampio:home")

    assert client.session["_auth_user_id"] == str(unfinished.pk)
    assert EmailAddress.objects.get(user=unfinished).verified
    attackers_browser = Client()
    attackers_browser.post(reverse("account_login"), {"login": VICTIM, "password": password})
    assert "_auth_user_id" not in attackers_browser.session
    in_the_app = app_post(Client(), "/auth/login", {"email": VICTIM, "password": password})
    assert in_the_app.status_code == 400


def give_social_account(user):
    SocialAccount.objects.create(user=user, provider="google", uid="attacker-1")


def give_api_token(user):
    Token.objects.create(user=user)


def give_device_token(user):
    DeviceToken.issue(user)


def give_passkey(user):
    Authenticator.objects.create(user=user, type=Authenticator.Type.WEBAUTHN, data={})


def give_last_login(user):
    user.last_login = timezone.now()
    user.save()


@pytest.mark.parametrize(
    "give_way_in", [give_social_account, give_api_token, give_device_token, give_passkey, give_last_login]
)
def test_an_unconfirmed_account_with_another_way_in_is_never_handed_over(client, mocker, mailoutbox, give_way_in):
    signup(Client(), email=VICTIM)
    unfinished = get_user_model().objects.get(email=VICTIM)
    give_way_in(unfinished)
    mailoutbox.clear()

    client.post(reverse("account_reset_password"), {"email": VICTIM})
    complete_google_login(client, mocker, VICTIM_CLAIMS)

    assert not [message for message in mailoutbox if "/password/reset/key/" in message.body]
    assert not SocialAccount.objects.filter(uid="victim-1").exists()


def test_the_owner_of_an_unfinished_sign_up_gets_a_reset_link(client, mailoutbox):
    signup(Client(), email=VICTIM)
    mailoutbox.clear()

    client.post(reverse("account_reset_password"), {"email": VICTIM})

    [message] = mailoutbox
    assert "/password/reset/key/" in message.body


def test_a_confirmed_second_address_still_reaches_its_account(client, mocker, mailoutbox, user):
    EmailAddress.objects.create(user=user, email="kai@gmail.com", verified=True)

    client.post(reverse("account_reset_password"), {"email": "kai@gmail.com"})
    complete_google_login(client, mocker, {"sub": "kai-1", "email": "kai@gmail.com", "email_verified": True})

    assert "/password/reset/key/" in mailoutbox[0].body
    assert SocialAccount.objects.get(uid="kai-1").user == user


@pytest.fixture(params=["confirmed", "never confirmed"])
def existing_account(request, mailoutbox):
    """An account signed up with the victim's address, with the address confirmed or not."""
    signup(Client(), email=VICTIM)
    if request.param == "confirmed":
        Client().post(confirmation_link(mailoutbox[0]))
    some_time_later(mailoutbox)
    return get_user_model().objects.get(email=VICTIM)


# Apple sends the flag as text.
@pytest.mark.parametrize(
    ("complete_login", "unverified"), [(complete_google_login, False), (complete_apple_login, "false")]
)
def test_an_address_the_provider_did_not_verify_does_not_open_the_existing_account(
    client, mocker, existing_account, complete_login, unverified
):
    response = complete_login(client, mocker, {"sub": "attacker-1", "email": VICTIM, "email_verified": unverified})
    assert response.url == reverse("socialaccount_signup")
    confirm_age(client, VICTIM)

    assert "_auth_user_id" not in client.session
    assert not SocialAccount.objects.exists()
    assert get_user_model().objects.get() == existing_account
    existing_account.refresh_from_db()
    assert existing_account.check_password("Sup3r-secret-pass")


def test_an_address_the_provider_did_not_verify_does_not_open_the_existing_account_in_the_app(
    existing_account, google_app, identity_keys  # noqa: F811
):
    token = id_token(
        issuer="https://accounts.google.com", audience="ios.apps.googleusercontent.com", email=VICTIM,
        subject="attacker-1", email_verified=False,
    )

    pending = provider_sign_in("google", "ios.apps.googleusercontent.com", token)
    assert pending.status_code == 401
    response = provider_sign_up(pending, {"email": VICTIM, "at_least_18": True})

    assert response.status_code == 401
    assert not SocialAccount.objects.exists()
    assert not DeviceToken.objects.exists()
    assert get_user_model().objects.get() == existing_account
