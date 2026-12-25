"""A token that is no longer valid opens nothing: not after its owner replaced or revoked it, not after a device was
signed out, and not after the operator deactivated the account. A stored answer of the API stays with its user."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import DeviceToken
from mampio.tests.attacks.helpers import Records, signed_in
from mampio.tests.mcp_client import mcp_http_client, post_rpc

pytestmark = pytest.mark.django_db(transaction=True)

LISTS = "shopping-list-list"


def opens_the_api(token: str) -> bool:
    """Whether the REST API answers the token; anything but an answer or a 401 fails."""
    response = Client().get(reverse(LISTS), headers={"Authorization": f"Bearer {token}"})
    assert response.status_code in (200, 401)
    return response.status_code == 200


def opens_mcp(token: str) -> bool:
    """Whether the MCP server answers the token; anything but an answer or a 401 fails."""
    with mcp_http_client() as client:
        response = post_rpc(client, "tools/call", {"name": "list_shopping_lists", "arguments": {}},
                            authorization=f"Bearer {token}")
    assert response.status_code == 401 or not response.json()["result"].get("isError"), response.text
    return response.status_code == 200


def replace_token(victim: Records) -> None:
    signed_in(victim.user).post(reverse("mampio:settings-api-token"), {"action": "create"})


def revoke_token(victim: Records) -> None:
    signed_in(victim.user).post(reverse("mampio:settings-api-token"), {"action": "revoke"})


def deactivate(victim: Records) -> None:
    victim.user.is_active = False
    victim.user.save()


@pytest.mark.parametrize("withdraw", [replace_token, revoke_token, deactivate])
def test_a_withdrawn_personal_token_opens_nothing(victim, withdraw):
    stolen = victim.token.key
    assert opens_the_api(stolen) and opens_mcp(stolen)

    withdraw(victim)

    assert not opens_the_api(stolen)
    assert not opens_mcp(stolen)


def sign_out_device(victim: Records) -> None:
    device = victim.user.device_tokens.get(name="Stolen phone")
    signed_in(victim.user).post(reverse("mampio:settings-device-sign-out", args=[device.pk]))


@pytest.mark.parametrize("withdraw", [sign_out_device, deactivate])
def test_a_withdrawn_device_token_opens_nothing(victim, withdraw):
    stolen = DeviceToken.issue(victim.user, "Stolen phone")
    assert opens_the_api(stolen)

    withdraw(victim)

    assert not opens_the_api(stolen)


def test_a_known_idempotency_key_does_not_replay_another_users_answer(attacker, victim):
    """The attacker repeats the victim's request with the same key and body, which would return the stored answer."""
    def send(person: Records):
        return Client().post(
            reverse(LISTS), {"title": "Same title"}, content_type="application/json",
            headers={"Authorization": f"Bearer {person.token.key}", "Idempotency-Key": "known-key"},
        )

    first = send(victim)
    second = send(attacker)

    assert second.status_code == 201
    assert "Idempotent-Replayed" not in second
    assert second.json()["id"] != first.json()["id"]
    assert attacker.user.shopping_lists.filter(pk=second.json()["id"]).exists()
