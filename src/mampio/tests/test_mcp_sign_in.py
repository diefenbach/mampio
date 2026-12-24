"""The MCP endpoint over HTTP without and with a token: how clients detect that a token is required."""

import pytest
from rest_framework.authtoken.models import Token

from mampio.models import ShoppingList
from mampio.tests.mcp_client import mcp_http_client

pytestmark = pytest.mark.django_db(transaction=True)

INITIALIZE = {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "probe", "version": "1"},
}


@pytest.fixture
def client():
    """An HTTP client that sends no token by itself."""
    with mcp_http_client() as client:
        yield client


def post(client, method, params=None, authorization=None):
    """Send one JSON-RPC request, with the Authorization header if one is given."""
    headers = {"Accept": "application/json, text/event-stream"}
    if authorization is not None:
        headers["Authorization"] = authorization
    return client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers,
    )


def assert_asks_for_a_token(response):
    """A 401 that names the Bearer scheme and does not point to an OAuth sign-in."""
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert "Bearer <token>" in response.json()["error_description"]


@pytest.mark.parametrize(("method", "params"), [("initialize", INITIALIZE), ("tools/list", None)])
def test_a_probe_without_a_token_is_asked_for_one(client, method, params):
    assert_asks_for_a_token(post(client, method, params))


@pytest.mark.parametrize("authorization", ["", "Basic abc", "Bearer "])
def test_a_header_without_a_bearer_token_is_asked_for_one(client, authorization):
    assert_asks_for_a_token(post(client, "tools/list", authorization=authorization))


def test_an_event_stream_without_a_token_is_refused_instead_of_held_open(client):
    # HEAD instead of GET: a server without the check would hold the GET open and hang this test.
    response = client.head("/mcp", headers={"Accept": "text/event-stream"})

    assert response.status_code == 401


def test_an_unknown_token_is_refused_before_any_tool_runs(client):
    response = post(client, "initialize", INITIALIZE, authorization="Bearer not-a-token")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error_description"] == "The Mampio token is invalid."


def test_a_replaced_token_is_refused(client, user):
    token = Token.objects.create(user=user)
    authorization = f"Bearer {token.key}"
    assert post(client, "tools/list", authorization=authorization).status_code == 200

    token.delete()

    assert post(client, "tools/list", authorization=authorization).status_code == 401


@pytest.mark.parametrize("path", [
    "/.well-known/oauth-protected-resource/mcp",
    "/.well-known/oauth-protected-resource",
    "/.well-known/oauth-authorization-server",
    "/.well-known/openid-configuration",
])
def test_no_oauth_sign_in_is_advertised(client, path):
    assert client.get(path).status_code == 404


def test_the_token_owner_connects_and_uses_a_tool(client, user):
    authorization = f"Bearer {Token.objects.create(user=user).key}"

    connected = post(client, "initialize", INITIALIZE, authorization)
    called = post(client, "tools/call", {
        "name": "create_shopping_list", "arguments": {"title": "Weekend", "date": "2026-12-26"},
    }, authorization)

    assert connected.json()["result"]["serverInfo"]["name"] == "Mampio"
    assert called.status_code == 200 and not called.json()["result"].get("isError")
    assert ShoppingList.objects.get().user == user
