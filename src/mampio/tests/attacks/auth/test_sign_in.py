"""Someone without the right password, or with an address they never confirmed, tries to sign in on the web."""

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.urls import reverse

pytestmark = pytest.mark.django_db

PASSWORD = "test-password"


def sign_in(client, email: str, password: str) -> bool:
    """Send the login form and return whether the browser is signed in afterwards."""
    client.post(reverse("account_login"), {"login": email, "password": password})
    return "_auth_user_id" in client.session


def test_guessing_one_accounts_password_is_stopped(client, user):
    """After five wrong guesses even the right password is refused, whatever address the guesses come from."""
    for number in range(5):
        client.defaults["HTTP_X_FORWARDED_FOR"] = f"203.0.113.{number}"
        assert not sign_in(client, user.email, f"guess-{number}")

    client.defaults["HTTP_X_FORWARDED_FOR"] = "203.0.113.99"
    assert not sign_in(client, user.email, PASSWORD)


def test_an_account_for_an_unconfirmed_address_cannot_sign_in(client, db):
    """Otherwise anyone could register with someone else's address and use the account in their name."""
    stranger = get_user_model().objects.create_user("someone-else@example.com", PASSWORD)
    address = EmailAddress.objects.create(user=stranger, email=stranger.email, verified=False, primary=True)

    assert not sign_in(client, stranger.email, PASSWORD)

    address.verified = True
    address.save()
    assert sign_in(client, stranger.email, PASSWORD)  # control: nothing else kept the account out
