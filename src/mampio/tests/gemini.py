"""A local HTTP server that plays Google's generateContent endpoint, shared by the unit and browser tests.

The real request code runs (URL, key header, JSON body, error handling) without touching the network.
"""

import base64
import io
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from mampio import image_generation

API_KEY = "test-gemini-key"


def png(size: tuple[int, int] = (2000, 1500)) -> bytes:
    """Return a PNG of the given size."""
    buffer = io.BytesIO()
    Image.new("RGB", size, "orange").save(buffer, "PNG")
    return buffer.getvalue()


def image_answer(data: bytes) -> tuple[int, dict]:
    """A successful generateContent answer carrying `data` as inline image."""
    parts = [{"text": "Here you go"}, {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode()}}]
    return 200, {"candidates": [{"content": {"parts": parts}}]}


def error_answer(status: int, message: str) -> tuple[int, dict]:
    """A Google API error answer."""
    return status, {"error": {"code": status, "message": message, "status": "ERROR"}}


class FakeGemini:
    """A local server answering POST requests from a queue of answers; records every request."""

    def __init__(self) -> None:
        self.answers: list[tuple[int, dict]] = []
        self.requests: list[dict] = []
        self.may_answer = threading.Event()  # clear it to keep a request waiting
        self.may_answer.set()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append({"path": self.path, "key": self.headers.get("x-goog-api-key"), "body": body})
                fake.may_answer.wait(10)
                status, answer = fake.answers.pop(0) if fake.answers else image_answer(png())
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/generate"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def prompts(self) -> list[str]:
        """The prompt text of every request received."""
        return [request["body"]["contents"][0]["parts"][0]["text"] for request in self.requests]


@pytest.fixture
def gemini(mocker, settings) -> Iterator[FakeGemini]:
    """Point the generator at a local fake Gemini server and configure a test key."""
    fake = FakeGemini()
    mocker.patch.object(image_generation, "ENDPOINT", fake.url)
    settings.GEMINI_API_KEY = API_KEY
    yield fake
    fake.server.shutdown()
    fake.server.server_close()
