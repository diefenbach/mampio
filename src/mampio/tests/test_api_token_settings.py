"""The personal API and MCP token on the settings page: create, replace and delete it, and the connection
instructions that show it only once revealed."""

import re

import pytest
from django.test import Client
from django.urls import reverse, reverse_lazy
from mcp.server.mcpserver.exceptions import ToolError
from rest_framework.authtoken.models import Token

from mampio.mcp_server import user_from_authorization
from mampio.tests.language import browser_language

pytestmark = pytest.mark.django_db

SETTINGS = reverse_lazy("mampio:settings")
TOKEN_URL = reverse_lazy("mampio:settings-api-token")
HTMX = {"HTTP_HX_REQUEST": "true"}
PLACEHOLDER = "&lt;your-token&gt;"


def _api_accepts(client: Client, key: str) -> bool:
    response = client.get(reverse("shopping-list-list"), HTTP_AUTHORIZATION=f"Bearer {key}")
    return response.status_code == 200


def _mcp_accepts(key: str) -> bool:
    try:
        user_from_authorization(f"Bearer {key}")
    except ToolError:
        return False
    return True


def _snippets(content: str) -> list[str]:
    return re.findall(r"<pre[^>]*>(.*?)</pre>", content, re.S)


def test_anonymous_users_are_sent_to_sign_in_and_get_no_token(client, user):
    response = client.post(TOKEN_URL, {"action": "create"})

    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))
    assert not Token.objects.exists()


def test_a_user_without_token_is_offered_to_create_one(client, user):
    client.force_login(user)

    content = client.get(SETTINGS).content.decode()

    assert "API & assistants" in content
    assert "You have no token yet." in content
    assert "Create token" in content
    assert "Delete token" not in content


def test_creating_a_token_without_javascript_reloads_the_settings_page(client, user, other_user):
    client.force_login(user)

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
    client.force_login(user)

    response = client.post(TOKEN_URL, {"action": "create"}, **HTMX)

    content = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in content
    assert content.lstrip().startswith('<section class="card settings-card settings-card-wide" id="settings-api"')
    assert "data-revealed" in content
    assert f'data-api-token="{Token.objects.get(user=user).key}"' in content


def test_a_new_token_replaces_the_old_one_for_the_api_and_mcp(client, user):
    old = Token.objects.create(user=user).key
    client.force_login(user)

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
        assert "You have no token yet." in response.content.decode()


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


def test_snippets_show_a_placeholder_and_never_the_token_until_it_is_revealed(client, user):
    key = Token.objects.create(user=user).key
    client.force_login(user)

    content = client.get(SETTINGS).content.decode()

    snippets = _snippets(content)
    assert len(snippets) >= 6
    assert all(key not in snippet for snippet in snippets)
    assert all(PLACEHOLDER in snippet for snippet in snippets if "Authorization" in snippet or "TOKEN=" in snippet)
    assert "data-revealed" not in content


def test_without_a_token_the_hint_names_the_placeholder(client, user):
    client.force_login(user)

    content = client.get(SETTINGS).content.decode()

    assert "Replace &lt;your-token&gt; with your token once you have created one." in content


def test_connection_instructions_name_the_real_addresses(client, user):
    client.force_login(user)

    content = client.get(SETTINGS, secure=True).content.decode()

    assert "claude mcp add --transport http mampio https://testserver/mcp" in content
    assert "codex mcp add mampio --url https://testserver/mcp --bearer-token-env-var MAMPIO_TOKEN" in content
    assert '"mcp-remote",\n        "https://testserver/mcp"' in content
    assert "https://testserver/api/v1/schema/chatgpt/" in content
    assert "https://testserver/api/v1/" in content


def test_settings_page_shows_the_card_in_german(client, user):
    client.force_login(user)

    with browser_language(client, "de"):
        content = client.get(SETTINGS).content.decode()

    assert "API & Assistenten" in content
    assert "Token erstellen" in content
