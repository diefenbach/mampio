"""Fetch an image from a foreign URL safely and re-encode it for storage.

This runs on the server with a URL a user supplied, so it guards against server-side request
forgery: only http(s), only public addresses (checked again after every redirect), the connection
goes to the checked address (no second DNS lookup), and size and time are bounded. The result is
decoded and re-encoded with Pillow, which rejects non-images and strips metadata.
"""

import http.client
import io
import ipaddress
import socket
import ssl
import threading
import time
from urllib.parse import urljoin, urlsplit

from django.utils.encoding import iri_to_uri
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps

MAX_REDIRECTS = 3
CONNECT_TIMEOUT = 5.0
TOTAL_TIMEOUT = 10.0
MAX_BYTES = 5 * 1024 * 1024
# Room for 48 megapixel phone photos. Below Pillow's own Image.MAX_IMAGE_PIXELS (89 million), which only warns.
MAX_PIXELS = 50_000_000
MAX_SIDE = 1600
ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")
_CHUNK = 64 * 1024
_REDIRECT_STATUSES = {301, 302, 303, 307, 308}


class ImageDownloadError(Exception):
    """The image could not be downloaded or is not a usable image.

    The message is a lazy translation: it is user-facing in the active language and can be logged
    in English.
    """


class NotAnImageError(ImageDownloadError):
    """The data is not a JPEG, PNG, WebP or GIF image Pillow can decode."""


def _public_address(host: str, port: int) -> str:
    """Resolve the host and return its first address; every address must be public.

    Raises ImageDownloadError when the name does not resolve or any address is loopback, private,
    link-local, multicast, reserved or unspecified; `ipaddress` classifies IPv4-mapped IPv6
    addresses by their IPv4 part.
    """
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise ImageDownloadError(_("The image server could not be found.")) from None
    addresses = []
    for info in infos:
        address = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        if (not address.is_global or address.is_loopback or address.is_private
                or address.is_link_local or address.is_multicast or address.is_reserved
                or address.is_unspecified):
            raise ImageDownloadError(_("The image address is not allowed."))
        addresses.append(str(address))
    if not addresses:
        raise ImageDownloadError(_("The image server could not be found."))
    return addresses[0]


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """An HTTP connection to a fixed, already checked IP address; Host stays the hostname."""

    def __init__(self, host: str, port: int, ip: str, timeout: float) -> None:
        super().__init__(host, port, timeout=timeout)
        self._ip = ip
        self.opened: socket.socket | None = None

    def connect(self) -> None:
        """Open the TCP connection to the checked address instead of resolving the host again."""
        self.sock = self.opened = socket.create_connection((self._ip, self.port), self.timeout)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """An HTTPS connection to a fixed, already checked IP address, verifying the hostname's cert."""

    def __init__(self, host: str, port: int, ip: str, timeout: float) -> None:
        self._tls = ssl.create_default_context()
        super().__init__(host, port, timeout=timeout, context=self._tls)
        self._ip = ip
        self.opened: socket.socket | None = None

    def connect(self) -> None:
        """Open TCP to the checked address, then TLS with SNI and verification for the hostname."""
        sock = socket.create_connection((self._ip, self.port), self.timeout)
        # The handshake runs once `opened` is set, so the deadline can cut it off too.
        tls = self._tls.wrap_socket(sock, server_hostname=self.host, do_handshake_on_connect=False)
        self.sock = self.opened = tls
        tls.do_handshake()


def _remaining(deadline: float) -> float:
    """Return the seconds left before the deadline; raise ImageDownloadError when none are left."""
    left = deadline - time.monotonic()
    if left <= 0:
        raise ImageDownloadError(_("The image server took too long to answer."))
    return left


def _cut_off_at(deadline: float, connection: _PinnedHTTPConnection | _PinnedHTTPSConnection) -> threading.Timer:
    """Start a timer that shuts the connection's socket down at the deadline; cancel it when the download is over.

    A socket timeout bounds only each single receive, and TLS handshake and headers take any number of them: a
    server that sends a byte now and then would hold the download for as long as it likes.
    """
    def shut_down() -> None:
        if connection.opened is not None:
            try:
                # Not SSLSocket.shutdown, which would take the TLS state away from the thread that is reading.
                socket.socket.shutdown(connection.opened, socket.SHUT_RDWR)
            except OSError:
                pass  # already closed

    timer = threading.Timer(_remaining(deadline), shut_down)
    timer.daemon = True
    timer.start()
    return timer


def fetch_image_bytes(url: str, deadline: float | None = None) -> bytes:
    """Download at most MAX_BYTES from a public http(s) URL, following at most MAX_REDIRECTS.

    Gives up after TOTAL_TIMEOUT seconds, or at `deadline` (as in time.monotonic) when that is earlier; only the
    system's name lookup can take longer. No cookies or credentials are sent. Raises ImageDownloadError on any failure.
    """
    own_deadline = time.monotonic() + TOTAL_TIMEOUT
    deadline = own_deadline if deadline is None else min(deadline, own_deadline)
    for _attempt in range(MAX_REDIRECTS + 1):
        try:
            parts = urlsplit(url)
            given_port = parts.port
        except ValueError:  # possible after a redirect, whose address nothing has validated
            raise ImageDownloadError(_("Enter a valid image URL.")) from None
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ImageDownloadError(_("Only http and https image URLs can be downloaded."))
        if parts.username or parts.password:
            raise ImageDownloadError(_("Image URLs with credentials are not allowed."))
        port = given_port or (443 if parts.scheme == "https" else 80)
        ip = _public_address(parts.hostname, port)
        connection_class = _PinnedHTTPSConnection if parts.scheme == "https" else _PinnedHTTPConnection
        connection = connection_class(parts.hostname, port, ip, min(CONNECT_TIMEOUT, _remaining(deadline)))
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"
        timer = _cut_off_at(deadline, connection)
        try:
            # http.client sends only ASCII; existing percent escapes stay as they are.
            connection.request("GET", iri_to_uri(path), headers={
                "User-Agent": "Mampio image fetcher", "Accept": "image/*",
            })
            response = connection.getresponse()
            if response.status in _REDIRECT_STATUSES:
                location = response.getheader("Location")
                if not location:
                    raise ImageDownloadError(_("The image server answered with an error."))
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise ImageDownloadError(_("The image server answered with an error."))
            length = response.getheader("Content-Length")
            if length and length.isdigit() and int(length) > MAX_BYTES:
                raise ImageDownloadError(_("The image is too large."))
            body = bytearray()
            while True:
                left = _remaining(deadline)
                if connection.sock is not None:
                    connection.sock.settimeout(left)
                chunk = response.read1(_CHUNK)
                if not chunk:
                    _remaining(deadline)  # a connection cut off at the deadline ends like a complete one
                    return bytes(body)
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise ImageDownloadError(_("The image is too large."))
        except (OSError, http.client.HTTPException, ValueError):
            _remaining(deadline)  # says so when the deadline cut the connection off
            raise ImageDownloadError(_("The image server could not be reached.")) from None
        finally:
            timer.cancel()
            connection.close()
    raise ImageDownloadError(_("The image URL redirects too often."))


def reencode_image(data: bytes, *, max_side: int = MAX_SIDE, quality: int = 85) -> bytes:
    """Decode JPEG, PNG, WebP or GIF data and return it as WebP, at most `max_side` px per side.

    Re-encoding drops metadata. Raises NotAnImageError for other data and ImageDownloadError for
    too many pixels.
    """
    try:
        with Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ImageDownloadError(_("The image is too large."))
            image.seek(0)
            if image.mode in ("RGB", "RGBA", "L", "CMYK") and "transparency" not in image.info:
                # Shrink before the steps below copy the picture: a 48 megapixel one takes about 200 MB per copy.
                # Palette pictures would lose quality. draft() lets a JPEG be decoded at a fraction of its size (at
                # least twice the target); thumbnail() alone asks for a square, which a 4:3 photo is too narrow for.
                shrink = 2 * max_side / max(image.size)
                image.draft(None, (int(image.width * shrink), int(image.height * shrink)))
                image.thumbnail((max_side, max_side))
            picture = ImageOps.exif_transpose(image)
            has_alpha = picture.mode in ("RGBA", "LA", "PA") or "transparency" in picture.info
            picture = picture.convert("RGBA" if has_alpha else "RGB")
            picture.thumbnail((max_side, max_side))
            output = io.BytesIO()
            picture.save(output, format="WEBP", quality=quality)
            return output.getvalue()
    except ImageDownloadError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise NotAnImageError(_("The URL does not point to a supported image.")) from None


def download_image(url: str, deadline: float | None = None) -> bytes:
    """Fetch the URL, at the latest until `deadline`, and return the image re-encoded as WebP.

    Raises ImageDownloadError.
    """
    return reencode_image(fetch_image_bytes(url) if deadline is None else fetch_image_bytes(url, deadline))
