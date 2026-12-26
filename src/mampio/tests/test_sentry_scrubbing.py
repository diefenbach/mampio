"""What production sends to Sentry: events built by the real SDK with the production options, caught instead of sent,
must hold no password, token, cookie or personal data, but still say what failed and where."""

import importlib
import json
import logging
import urllib.request
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
import sentry_sdk
from django.core.handlers.wsgi import WSGIHandler
from django.db import IntegrityError
from django.http import HttpRequest, HttpResponse
from django.test import RequestFactory
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from accounts.models import DeviceToken
from mampio.tests.test_apple_revocation import apple as apple, connect_apple, delete_on_the_web, unreachable
from mampio.tests.test_settings import _production_environment
from project import urls as project_urls
from mampio.tests.tokens import token_for

PASSWORD = "correct-horse-battery"
COOKIE = "cookie-value-1234567890"
SESSION_TOKEN = "wq9n3l1k0x4c3v8b7n6m5a2s1d0f9g8h"
RESET_KEY = "2f-dabc12-0123456789abcdef0123456789abcdef"
SHARE_TOKEN = "Zk3xV0mPq8sT1uW2yA4bCd"


@csrf_exempt
def failing_view(request: HttpRequest) -> HttpResponse:
    """A bug that has the secrets of the request in its variables, its log records and its error message."""
    password = request.POST.get("confirmation", "")
    token = request.headers.get("Authorization", "")
    logging.getLogger("mampio").error("Could not mail kai@example.com with %s", token)
    raise IntegrityError(
        f"Key (email)=(kai@example.com) already exists. {len(password)} {token.removeprefix('Bearer ')}"
    )


def failing_download_view(request: HttpRequest, port: int) -> HttpResponse:
    """A bug right after calling another server, which Sentry notes as a breadcrumb and a trace span."""
    urllib.request.urlopen(f"http://127.0.0.1:{port}/picture.png?signature={SESSION_TOKEN}").close()
    raise RuntimeError("broken picture")


urlpatterns = [
    path("fail/after-download/<int:port>/", failing_download_view),
    path("fail/", failing_view),
    path("accounts/password/reset/key/<key>/", lambda request, key: failing_view(request)),
    path("accounts/confirm-email/<key>/", lambda request, key: failing_view(request)),
    path("r/<token>/", lambda request, token: failing_view(request)),
    *project_urls.urlpatterns,
]


class PictureServer(BaseHTTPRequestHandler):
    """Answers every GET with an empty 200."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()


class CaughtEvents(Transport):
    """Keeps what would go to Sentry."""

    def __init__(self) -> None:
        super().__init__()
        self.payloads: list[dict] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        for item in envelope.items:
            if item.type in ("event", "transaction"):
                self.payloads.append(json.loads(item.payload.get_bytes()))

    def text(self) -> str:
        return json.dumps(self.payloads)

    def errors(self) -> list[dict]:
        return [payload for payload in self.payloads if payload.get("type") != "transaction"]


@pytest.fixture
def sentry(monkeypatch, mocker, settings) -> Iterator[CaughtEvents]:
    """Sentry started with exactly the options of the production settings, except that every request is traced."""
    _production_environment(monkeypatch)
    monkeypatch.setenv("SENTRY_DSN", "https://key@sentry.example.test/1")
    init = mocker.patch("sentry_sdk.init")
    importlib.reload(importlib.import_module("project.settings.production"))
    options = init.call_args.kwargs
    mocker.stop(init)
    caught = CaughtEvents()
    settings.ROOT_URLCONF = __name__
    sentry_sdk.init(**options | {"traces_sample_rate": 1.0, "transport": caught})
    yield caught
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)


def send(request: HttpRequest) -> None:
    """Send a failing request through the WSGI application, as gunicorn does: there Sentry reads address and headers.

    Django's test client would skip that part.
    """
    request.environ["HTTP_COOKIE"] = f"sessionid={COOKIE}"
    statuses: list[str] = []
    response = WSGIHandler()(request.environ, lambda status, headers: statuses.append(status))
    b"".join(response)
    response.close()
    assert statuses == ["500 Internal Server Error"]


def test_a_failed_request_reports_no_secret_and_no_personal_data(sentry, user):
    personal, device = token_for(user).key, DeviceToken.issue(user)

    for token in (personal, device):
        send(RequestFactory().post(
            f"/fail/?code={SESSION_TOKEN}",
            {"confirmation": PASSWORD, "email": user.email},
            headers={
                "Authorization": f"Bearer {token}",
                "X-Session-Token": SESSION_TOKEN,
                "X-Device-Name": "Kai's iPhone",
                "X-Forwarded-For": "203.0.113.7",
                "Referer": f"https://app.mampio.com/accounts/password/reset/key/{RESET_KEY}/",
            },
        ))

    sent = sentry.text()
    assert sentry.errors() and len(sentry.payloads) > len(sentry.errors()), "both errors and traces were sent"
    for secret in (
        PASSWORD, personal, device, SESSION_TOKEN, COOKIE, RESET_KEY, user.email, "Kai's iPhone", "203.0.113.7"
    ):
        assert secret not in sent


def test_a_json_request_body_is_not_reported(sentry, user):
    send(RequestFactory().post("/fail/", {"confirmation": PASSWORD, "email": user.email}, content_type="application/json"))

    assert sentry.errors()
    assert PASSWORD not in sentry.text()


@pytest.mark.parametrize(
    ("address", "secret"),
    [
        (f"/accounts/password/reset/key/{RESET_KEY}/", RESET_KEY),
        (f"/accounts/confirm-email/{RESET_KEY}/", RESET_KEY),
        (f"/r/{SHARE_TOKEN}/", SHARE_TOKEN),
    ],
    ids=["password reset", "email confirmation", "shared recipe"],
)
def test_secrets_in_the_address_are_not_reported(sentry, db, address, secret):
    send(RequestFactory().get(address))

    assert sentry.errors()
    assert secret not in sentry.text()


def test_the_query_of_an_outgoing_request_is_not_reported(sentry, db):
    server = HTTPServer(("127.0.0.1", 0), PictureServer)
    Thread(target=server.handle_request).start()

    send(RequestFactory().get(f"/fail/after-download/{server.server_port}/"))
    server.server_close()

    assert "/picture.png" in sentry.text()
    assert SESSION_TOKEN not in sentry.text()


def test_the_command_line_is_not_reported(sentry, db, monkeypatch):
    """`manage.py shell -c` has a whole program in it, with whatever names and passwords the operator typed."""
    command = f"User.objects.get(first_name='Annegret').set_password('{PASSWORD}')"
    monkeypatch.setattr("sys.argv", ["manage.py", "shell", "-c", command])

    send(RequestFactory().get("/fail/"))

    assert sentry.errors()
    assert PASSWORD not in sentry.text()
    assert "Annegret" not in sentry.text()


def test_the_report_still_says_what_failed_and_where(sentry, db):
    send(RequestFactory().post("/fail/", {"confirmation": PASSWORD}, headers={"User-Agent": "Safari"}))

    [error] = [event for event in sentry.errors() if "exception" in event]
    exception = error["exception"]["values"][-1]
    assert exception["type"] == "IntegrityError"
    assert "already exists" in exception["value"]
    assert exception["stacktrace"]["frames"][-1]["function"] == "failing_view"
    assert error["request"]["url"] == "http://testserver/fail/"
    assert error["request"]["method"] == "POST"
    assert error["request"]["headers"]["User-Agent"] == "Safari"
    assert error["transaction"] == "/fail/"


def test_a_failed_apple_revocation_reports_no_apple_token(sentry, client, user, apple):
    connect_apple(user)
    apple.failure = unreachable

    delete_on_the_web(client, user, refresh_token="apple-refresh-token")

    assert [error["logentry"]["message"] for error in sentry.errors()] == [
        "Revoking the Apple tokens of a deleted account failed"
    ]
    for secret in ("apple-refresh-token", "eyJ", "apple-1", user.email):
        assert secret not in sentry.text()
