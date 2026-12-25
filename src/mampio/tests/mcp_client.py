"""An MCP client over HTTP, as assistants use the server: the fixture `rpc` for the user, `mcp_http` for anyone."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pytest
from starlette.testclient import TestClient

from mampio.mcp_server import main, mcp
from mampio.tests.tokens import token_for


@contextmanager
def mcp_http_client() -> Iterator[TestClient]:
    """Yield a client of the application that `python -m mampio.mcp_server` serves, with the options it is started
    with; only the network server around it is replaced."""
    served = []

    def keep_application(*, transport: str, port: int, **options) -> None:
        served.append(mcp.streamable_http_app(**options))

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MCP_ALLOWED_HOSTS", "testserver")
        patch.setattr(mcp, "run", keep_application)  # not uvicorn's: browser tests already run an event loop
        main()
    with TestClient(served[0]) as client:
        yield client


def post_rpc(client: TestClient, method: str, params: dict | None = None, *, authorization: str | None = None):
    """Send one JSON-RPC request with the given Authorization header (none by default); returns the response."""
    headers = {"Accept": "application/json, text/event-stream"}
    if authorization is not None:
        headers["Authorization"] = authorization
    return client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers,
    )


@contextmanager
def mcp_http() -> Iterator[Callable[..., dict]]:
    """Run the server and yield `post_rpc` for it, which returns the result of the answer."""
    with mcp_http_client() as client:
        yield lambda *args, **options: post_rpc(client, *args, **options).json()["result"]


@pytest.fixture
def rpc(user):
    """Send one JSON-RPC request to /mcp with the user's token and return its result."""
    token = token_for(user)
    with mcp_http() as send:
        yield lambda method, params=None: send(method, params, authorization=f"Bearer {token.key}")
