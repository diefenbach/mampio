"""The app asks whether Sign in with Apple is connected before it deletes the account."""

import pytest
from allauth.socialaccount.models import SocialAccount

from accounts.models import DeviceToken

pytestmark = pytest.mark.django_db

ACCOUNT_URL = "/api/v1/account/"


@pytest.mark.parametrize("provider,connected", [("apple", True), ("google", False), (None, False)])
def test_the_app_learns_whether_apple_is_connected(client, user, other_user, provider, connected):
    SocialAccount.objects.create(user=other_user, provider="apple", uid="apple-2")
    if provider:
        SocialAccount.objects.create(user=user, provider=provider, uid="uid-1")

    response = client.get(ACCOUNT_URL, headers={"Authorization": f"Bearer {DeviceToken.issue(user)}"})

    assert response.status_code == 200
    assert response.json() == {"apple_connected": connected}


def test_the_account_endpoint_needs_a_token(client):
    assert client.get(ACCOUNT_URL).status_code == 401
