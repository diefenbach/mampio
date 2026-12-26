"""Before it deletes the account, the app asks whether Sign in with Apple is connected and what confirms the deletion."""

import pytest
from allauth.socialaccount.models import SocialAccount

from accounts.models import DeviceToken, User

pytestmark = pytest.mark.django_db

ACCOUNT_URL = "/api/v1/account/"


@pytest.mark.parametrize("provider,connected", [("apple", True), ("google", False), (None, False)])
def test_the_app_learns_whether_apple_is_connected(client, user, other_user, provider, connected):
    SocialAccount.objects.create(user=other_user, provider="apple", uid="apple-2")
    if provider:
        SocialAccount.objects.create(user=user, provider=provider, uid="uid-1")

    response = client.get(ACCOUNT_URL, headers={"Authorization": f"Bearer {DeviceToken.issue(user)}"})

    assert response.status_code == 200
    assert response.json()["apple_connected"] is connected


def test_the_account_endpoint_needs_a_token(client):
    assert client.get(ACCOUNT_URL).status_code == 401


@pytest.mark.parametrize(
    ("email", "has_password", "expected", "accepted"),
    [
        ("anna@example.com", True, "password", "correct horse battery staple"),
        ("x7k2p9@privaterelay.appleid.com", True, "password", "correct horse battery staple"),
        ("anna@example.com", False, "email", "anna@example.com"),
        ("x7k2p9@privaterelay.appleid.com", False, "word", "DELETE"),
        ("X7k2p9@PrivateRelay.AppleID.com", False, "word", "LÖSCHEN"),
    ],
)
def test_the_app_learns_what_confirms_the_deletion_and_that_deletes_the_account(
    client, user, email, has_password, expected, accepted
):
    user.email = email
    if has_password:
        user.set_password("correct horse battery staple")
    else:
        user.set_unusable_password()
    user.save()
    headers = {"Authorization": f"Bearer {DeviceToken.issue(user)}"}

    answer = client.get(ACCOUNT_URL, headers=headers).json()
    deleted = client.post(
        f"{ACCOUNT_URL}delete/", {"confirmation": accepted}, content_type="application/json", headers=headers
    )

    assert answer["delete_confirmation"] == expected
    assert deleted.status_code == 204
    assert not User.objects.filter(pk=user.pk).exists()
