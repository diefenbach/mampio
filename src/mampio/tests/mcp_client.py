"""An MCP client over HTTP, as assistants use the server: `mcp_http_client` and the fixture `rpc`."""

import pytest
from mcp.server.transport_security import TransportSecuritySettings
from rest_framework.authtoken.models import Token
from starlette.testclient import TestClient

from mampio.mcp_server import mcp


def mcp_http_client() -> TestClient:
    """An HTTP client for the MCP server's app; use it in a `with` block, which starts and stops the server."""
    return TestClient(mcp.streamable_http_app(
        json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    ))


@pytest.fixture
def rpc(user):
    """Send one JSON-RPC request to /mcp with the user's token and return its result."""
    token = Token.objects.create(user=user)

    def send(method: str, params: dict | None = None) -> dict:
        response = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token.key}"},
        )
        return response.json()["result"]

    with mcp_http_client() as client:
        yield send
