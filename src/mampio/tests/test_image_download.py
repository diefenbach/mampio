"""The image fetcher refuses non-public addresses, bounds redirects, size and time, and only
returns re-encoded images.

A local HTTP server plays the image host. Name resolution and the TCP connect are replaced at the
socket boundary: test hostnames resolve to the addresses a test chooses, and a connection to a
public test address reaches the local server. No test touches the real network.
"""

import io
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from django.urls import reverse
from PIL import Image
from rest_framework.authtoken.models import Token

from mampio import image_download
from mampio.image_download import ImageDownloadError, download_image
from mampio.models import Recipe

PUBLIC_IP = "93.184.215.14"
PUBLIC_IP6 = "2606:2800:21f:cb07:6820:80da:af6b:8b2c"


def picture(size=(64, 48), image_format="PNG", mode="RGB", **save_options) -> bytes:
    """Return an encoded image of the given size and format."""
    buffer = io.BytesIO()
    Image.new(mode, size, "orange" if mode == "RGB" else 1).save(buffer, image_format, **save_options)
    return buffer.getvalue()


class ImageHost:
    """A local web server with routes a test defines, and a record of what reached it."""

    def __init__(self) -> None:
        self.routes: dict[str, Callable[[BaseHTTPRequestHandler], None]] = {}
        self.requests: list[dict[str, str]] = []
        host = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                host.requests.append({"path": self.path, **{k.lower(): v for k, v in self.headers.items()}})
                route = host.routes.get(self.path)
                if route is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                route(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def body(self, path: str, data: bytes, status: int = 200, headers: dict[str, str] | None = None) -> None:
        """Serve `data` at `path` with a Content-Length."""
        def respond(handler: BaseHTTPRequestHandler) -> None:
            handler.send_response(status)
            for name, value in {"Content-Length": str(len(data)), **(headers or {})}.items():
                handler.send_header(name, value)
            handler.end_headers()
            try:
                handler.wfile.write(data)
            except OSError:
                pass  # the client stopped reading
        self.routes[path] = respond

    def redirect(self, path: str, location: str) -> None:
        """Answer `path` with a 302 to `location`."""
        def respond(handler: BaseHTTPRequestHandler) -> None:
            handler.send_response(302)
            handler.send_header("Location", location)
            handler.send_header("Content-Length", "0")
            handler.end_headers()
        self.routes[path] = respond

    def stream(self, path: str, chunks: Iterator[bytes], delay: float = 0) -> None:
        """Send `chunks` without a Content-Length, optionally pausing between them."""
        def respond(handler: BaseHTTPRequestHandler) -> None:
            handler.send_response(200)
            handler.send_header("Connection", "close")
            handler.end_headers()
            try:
                for chunk in chunks:
                    handler.wfile.write(chunk)
                    handler.wfile.flush()
                    time.sleep(delay)
            except OSError:
                pass  # the client stopped reading
        self.routes[path] = respond


@pytest.fixture(autouse=True)
def fetch_image() -> None:
    """Keep the real fetcher in this module (conftest fakes it elsewhere); the socket fakes in
    `host` keep it off the network."""


@pytest.fixture
def host(mocker) -> Iterator[ImageHost]:
    """Serve images locally; `images.test` resolves to a public address that reaches this server."""
    server = ImageHost()
    names: dict[str, list[str]] = {"images.test": [PUBLIC_IP]}
    connections: list[tuple[str, int]] = []
    real_getaddrinfo = socket.getaddrinfo
    real_create_connection = socket.create_connection

    def getaddrinfo(name, port, *args, **kwargs):
        if name in names:
            return [
                (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
                for ip in names[name]
            ]
        # IP literals resolve without DNS; any other name is unknown here.
        return real_getaddrinfo(name, port, *args, flags=socket.AI_NUMERICHOST)

    def create_connection(address, timeout=None, *args, **kwargs):
        connections.append(address)
        if address[0] in (PUBLIC_IP, PUBLIC_IP6):
            return real_create_connection(("127.0.0.1", server.port), timeout)
        raise AssertionError(f"connected to a non-public address {address}")

    mocker.patch.object(socket, "getaddrinfo", side_effect=getaddrinfo)
    mocker.patch.object(socket, "create_connection", side_effect=create_connection)
    server.names = names  # type: ignore[attr-defined]
    server.connections = connections  # type: ignore[attr-defined]
    yield server
    server.server.shutdown()
    server.server.server_close()


def test_a_public_image_is_downloaded_from_the_checked_address_and_reencoded(host):
    host.body("/big.png", picture((3200, 1600)))

    data = download_image("http://images.test/big.png")

    with Image.open(io.BytesIO(data)) as result:
        assert result.format == "WEBP"
        assert result.size == (1600, 800)
    assert host.connections == [(PUBLIC_IP, 80)]
    request = host.requests[0]
    assert request["host"] == "images.test"
    assert "cookie" not in request and "authorization" not in request


def test_an_ipv6_only_host_is_reached_over_its_public_address(host):
    host.names["v6.test"] = [PUBLIC_IP6]
    host.body("/a.png", picture())

    assert download_image("http://v6.test/a.png")
    assert host.connections == [(PUBLIC_IP6, 80)]


def test_metadata_is_dropped_by_reencoding(host):
    exif = Image.Exif()
    exif[0x010F] = "Camera maker"
    host.body("/photo.jpg", picture(image_format="JPEG", exif=exif.tobytes()))

    with Image.open(io.BytesIO(download_image("http://images.test/photo.jpg"))) as result:
        assert dict(result.getexif()) == {}


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
    "0.0.0.0", "224.0.0.1", "240.0.0.1", "192.0.2.1",
    "::1", "::", "fe80::1", "fc00::1", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1",
])
def test_a_name_resolving_to_a_non_public_address_is_refused_without_connecting(host, address):
    host.names["internal.test"] = [address]

    with pytest.raises(ImageDownloadError, match="not allowed"):
        download_image("http://internal.test/image.png")
    assert host.connections == []


def test_a_name_with_any_non_public_address_is_refused(host):
    host.names["mixed.test"] = [PUBLIC_IP, "10.0.0.7"]

    with pytest.raises(ImageDownloadError, match="not allowed"):
        download_image("http://mixed.test/image.png")
    assert host.connections == []


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8050/", "http://[::1]/", "http://169.254.169.254/latest/meta-data/",
    "http://2130706433/", "http://0x7f000001/", "http://localhost/",
])
def test_ip_literals_and_unknown_names_never_connect(host, url):
    with pytest.raises(ImageDownloadError):
        download_image(url)
    assert host.connections == []


@pytest.mark.parametrize("url", [
    "ftp://images.test/a.png", "file:///etc/passwd", "data:image/png;base64,AAAA",
    "gopher://images.test/", "http://user:secret@images.test/a.png", "http:///a.png",
])
def test_other_schemes_credentials_and_missing_hosts_are_refused(host, url):
    with pytest.raises(ImageDownloadError):
        download_image(url)
    assert host.connections == []


@pytest.mark.parametrize("location", [
    "http://169.254.169.254/latest/meta-data/", "http://internal.test/secret.png",
    "http://[::1]/", "ftp://images.test/a.png",
])
def test_a_redirect_to_a_refused_target_is_not_followed(host, location):
    host.names["internal.test"] = ["10.0.0.5"]
    host.redirect("/start", location)

    with pytest.raises(ImageDownloadError):
        download_image("http://images.test/start")
    assert host.connections == [(PUBLIC_IP, 80)]


def test_three_redirects_are_followed_and_a_fourth_is_refused(host):
    host.body("/final.png", picture())
    host.redirect("/r1", "/r2")
    host.redirect("/r2", "http://images.test/r3")
    host.redirect("/r3", "/final.png")
    host.redirect("/r0", "/r1")

    assert download_image("http://images.test/r1")
    with pytest.raises(ImageDownloadError, match="redirects too often"):
        download_image("http://images.test/r0")


def test_an_error_status_is_refused(host):
    host.body("/missing.png", b"gone", status=404)

    with pytest.raises(ImageDownloadError, match="answered with an error"):
        download_image("http://images.test/missing.png")


def test_a_declared_size_over_the_limit_is_refused(host):
    host.body("/huge.png", b"x" * (image_download.MAX_BYTES + 1))

    with pytest.raises(ImageDownloadError, match="too large"):
        download_image("http://images.test/huge.png")


def test_a_stream_over_the_limit_stops_reading(host):
    host.stream("/endless.png", iter([b"x" * 65536] * 200))

    with pytest.raises(ImageDownloadError, match="too large"):
        download_image("http://images.test/endless.png")


def test_a_slow_server_is_cut_off_at_the_total_timeout(host, mocker):
    mocker.patch.object(image_download, "TOTAL_TIMEOUT", 1.0)
    mocker.patch.object(image_download, "CONNECT_TIMEOUT", 0.5)
    host.stream("/slow.png", iter([b"x"] * 30), delay=0.2)

    started = time.monotonic()
    with pytest.raises(ImageDownloadError, match="took too long"):
        download_image("http://images.test/slow.png")
    assert time.monotonic() - started < 2.5


@pytest.mark.parametrize("data", [
    b"<html><body>Not an image</body></html>",
    picture(image_format="BMP"),
    picture(image_format="TIFF"),
    b"\x89PNG\r\n\x1a\n" + b"broken",
], ids=["html", "bmp", "tiff", "truncated-png"])
def test_anything_but_jpeg_png_webp_or_gif_is_refused(host, data):
    host.body("/fake.png", data, headers={"Content-Type": "image/png"})

    with pytest.raises(ImageDownloadError, match="supported image"):
        download_image("http://images.test/fake.png")


@pytest.mark.parametrize("image_format", ["JPEG", "PNG", "WEBP", "GIF"])
def test_the_allowed_formats_are_accepted(host, image_format):
    host.body("/a", picture(image_format=image_format))

    assert download_image("http://images.test/a")


def test_an_image_with_too_many_pixels_is_refused_before_decoding(host):
    host.body("/bomb.png", picture((8200, 6200), mode="1"))

    with pytest.raises(ImageDownloadError, match="too large"):
        download_image("http://images.test/bomb.png")


def trickle(host: ImageHost, data: bytes) -> None:
    """Answer every connection on the raw socket with `data`, one byte every 0.1 seconds."""
    def handle(connection: socket.socket, _address: object) -> None:
        try:
            for byte in data:
                connection.sendall(bytes([byte]))
                time.sleep(0.1)
        except OSError:
            pass  # the client gave up
        finally:
            connection.close()

    host.server.process_request = handle  # type: ignore[method-assign]


@pytest.mark.parametrize(("url", "data"), [
    ("http://images.test/a.png", b"HTTP/1.1 200 OK\r\nX-Slow: " + b"x" * 40),
    ("https://images.test/a.png", b"\x16\x03\x03\x40\x00" + b"\x02" * 60),  # a TLS record that never ends
], ids=["headers", "tls-handshake"])
def test_a_server_that_trickles_before_the_body_is_cut_off_at_the_total_timeout(host, mocker, url, data):
    mocker.patch.object(image_download, "TOTAL_TIMEOUT", 1.0)
    trickle(host, data)

    started = time.monotonic()
    with pytest.raises(ImageDownloadError, match="took too long"):
        download_image(url)
    assert time.monotonic() - started < 2.5


# Addresses http.client cannot send as they are


@pytest.mark.django_db(transaction=True)
def test_an_image_url_with_umlauts_and_spaces_creates_the_recipe_with_its_picture(host, client, user):
    encoded = "/bilder/k%C3%A4se%20kuchen.jpg?gr%C3%B6%C3%9Fe=1&x=%2F"
    host.body(encoded, picture(image_format="JPEG"))
    token = Token.objects.create(user=user)

    response = client.post(
        reverse("recipe-list"),
        json.dumps({"title": "Käsekuchen", "image_url": "http://images.test/bilder/käse%20kuchen.jpg?größe=1&x=%2F"}),
        content_type="application/json", headers={"Authorization": f"Bearer {token.key}"},
    )

    assert response.status_code == 201, response.content
    assert "image_download_error" not in response.json()
    assert [request["path"] for request in host.requests] == [encoded]
    assert Recipe.objects.get(user=user).image.name.startswith("recipes/downloaded/")


@pytest.mark.parametrize("location", ["http://[broken/a.png", "http://images.test:port/a.png"])
def test_a_redirect_to_a_malformed_address_is_refused(host, location):
    host.redirect("/start", location)

    with pytest.raises(ImageDownloadError):
        download_image("http://images.test/start")
