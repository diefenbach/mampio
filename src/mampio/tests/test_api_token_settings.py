"""The personal API and MCP token on the settings page: create, replace and delete it. The connection
instructions are on the help page (test_help_page.py)."""

import pytest
from django.test import Client
from django.urls import reverse, reverse_lazy
from mcp.server.mcpserver.exceptions import ToolError
from rest_framework.authtoken.models import Token

from mampio.mcp_server import user_from_authorization
from mampio.tests.conftest import sign_in_with_password
from mampio.tests.language import browser_language

pytestmark = pytest.mark.django_db

SETTINGS = reverse_lazy("mampio:settings")
TOKEN_URL = reverse_lazy("mampio:settings-api-token")
HTMX = {"HTTP_HX_REQUEST": "true"}


def _api_accepts(client: Client, key: str) -> bool:
    response = client.get(reverse("shopping-list-list"), HTTP_AUTHORIZATION=f"Bearer {key}")
    return response.status_code == 200


def _mcp_accepts(key: str) -> bool:
    try:
        user_from_authorization(f"Bearer {key}")
    except ToolError:
        return False
    return True


def test_anonymous_users_are_sent_to_sign_in_and_get_no_token(client, user):
    response = client.post(TOKEN_URL, {"action": "create"})

    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))
    assert not Token.objects.exists()


def _card(content: str) -> str:
    return content.split('id="settings-api"', 1)[1].split("</section>", 1)[0]


def test_a_user_without_token_is_offered_to_create_one(client, user):
    client.force_login(user)

    card = _card(client.get(SETTINGS).content.decode())

    assert "API & assistants" in card
    assert "Create a personal token to connect an AI assistant or your own scripts." in card
    assert 'name="action" value="create"' in card
    assert "Delete token" not in card
    assert "stops working at once" not in card


def test_a_token_is_shown_with_its_actions_and_the_warning_only(client, user):
    """The card stays short: the masked token, Show and Copy, the two actions and the warning, nothing else."""
    token = Token.objects.create(user=user)
    sign_in_with_password(client, user)

    card = _card(client.get(SETTINGS).content.decode())

    assert f'data-api-token="{token.key}"' in card
    assert 'name="action" value="create"' in card and "Create new token" in card
    assert 'name="action" value="revoke"' in card and "Delete token" in card
    assert "A new token replaces this one, and this one stops working at once." in card
    assert "Created on" not in card
    assert "Personal token" not in card
    assert "They sign in with your personal token." not in card


def test_creating_a_token_without_javascript_reloads_the_settings_page(client, user, other_user):
    sign_in_with_password(client, user)

    response = client.post(TOKEN_URL, {"action": "create"})

    assert response.status_code == 302
    assert response["Location"] == f"{SETTINGS}#settings-api"
    token = Token.objects.get(user=user)
    assert not Token.objects.filter(user=other_user).exists()
    assert _api_accepts(Client(), token.key)
    assert _mcp_accepts(token.key)
    content = client.get(SETTINGS).content.decode()
    assert "Create new token" in content
    assert "Delete token" in content
    assert "stops working at once" in content


def test_creating_a_token_with_htmx_returns_only_the_card_with_the_token_revealed(client, user):
    sign_in_with_password(client, user)

    response = client.post(TOKEN_URL, {"action": "create"}, **HTMX)

    content = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in content
    assert content.lstrip().startswith('<section class="card settings-card settings-card-wide" id="settings-api"')
    assert "data-revealed" in content
    assert f'data-api-token="{Token.objects.get(user=user).key}"' in content


def test_a_new_token_replaces_the_old_one_for_the_api_and_mcp(client, user):
    old = Token.objects.create(user=user).key
    sign_in_with_password(client, user)

    client.post(TOKEN_URL, {"action": "create"}, **HTMX)

    new = Token.objects.get(user=user).key
    assert new != old
    assert not _api_accepts(Client(), old)
    assert not _mcp_accepts(old)
    assert _api_accepts(Client(), new)
    assert _mcp_accepts(new)


@pytest.mark.parametrize("headers", [{}, HTMX])
def test_deleting_the_token_stops_it_for_the_api_and_mcp(client, user, other_user, headers):
    old = Token.objects.create(user=user).key
    other = Token.objects.create(user=other_user).key
    client.force_login(user)

    response = client.post(TOKEN_URL, {"action": "revoke"}, **headers)

    assert response.status_code in (200, 302)
    assert not Token.objects.filter(user=user).exists()
    assert not _api_accepts(Client(), old)
    assert not _mcp_accepts(old)
    assert _api_accepts(Client(), other)
    if headers:
        assert "Create a personal token" in response.content.decode()


def test_an_unknown_action_leaves_the_token_alone(client, user):
    key = Token.objects.create(user=user).key
    client.force_login(user)

    client.post(TOKEN_URL, {"action": "steal"})

    assert Token.objects.get(user=user).key == key


def test_token_actions_need_the_csrf_token(user):
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)

    response = client.post(TOKEN_URL, {"action": "create"})

    assert response.status_code == 403
    assert not Token.objects.exists()


def test_settings_point_to_the_help_page_instead_of_showing_the_instructions(client, user):
    Token.objects.create(user=user)
    client.force_login(user)

    content = client.get(SETTINGS).content.decode()

    assert f'<a href="{reverse("mampio:help")}#assistants">Help</a>' in content
    assert 'role="tab"' not in content
    assert "<pre" not in content
    assert "claude mcp add" not in content


def test_settings_page_shows_the_card_in_german(client, user):
    client.force_login(user)

    with browser_language(client, "de"):
        content = client.get(SETTINGS).content.decode()

    assert "API & Assistenten" in content
    assert "Token erstellen" in content
    assert "Erstelle ein persönliches Token, um einen KI-Assistenten oder deine eigenen Skripte zu verbinden." in content
