"""An MCP client over HTTP, as assistants use the server: the fixture `rpc`."""

import pytest
from mcp.server.transport_security import TransportSecuritySettings
from rest_framework.authtoken.models import Token
from starlette.testclient import TestClient

from mampio.mcp_server import mcp


@pytest.fixture
def rpc(user):
    """Send one JSON-RPC request to /mcp with the user's token and return its result."""
    token = Token.objects.create(user=user)
    app = mcp.streamable_http_app(
        json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    def send(method: str, params: dict | None = None) -> dict:
        response = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {token.key}"},
        )
        return response.json()["result"]

    with TestClient(app) as client:
        yield send
