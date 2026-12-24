"""An MCP client over HTTP, as assistants use the server: the fixture `rpc` for the user, `mcp_http` for anyone."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest
from mcp.server.transport_security import TransportSecuritySettings
from rest_framework.authtoken.models import Token
from starlette.testclient import TestClient

from mampio.mcp_server import mcp


@contextmanager
def mcp_http() -> Iterator[Callable[..., dict]]:
    """Run the server and yield a function that sends one JSON-RPC request with the given Authorization header (none
    by default) and returns its result."""
    app = mcp.streamable_http_app(
        json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    def send(method: str, params: dict | None = None, *, authorization: str | None = None) -> dict:
        headers = {"Accept": "application/json, text/event-stream"}
        if authorization is not None:
            headers["Authorization"] = authorization
        response = client.post(
            "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers,
        )
        return response.json()["result"]

    with TestClient(app) as client:
        yield send


@pytest.fixture
def rpc(user):
    """Send one JSON-RPC request to /mcp with the user's token and return its result."""
    token = Token.objects.create(user=user)
    with mcp_http() as send:
        yield lambda method, params=None: send(method, params, authorization=f"Bearer {token.key}")
