"""Bound the expensive work: how often one client may start it, and how many pictures are processed at a time.

Production runs a few single-request gunicorn workers, so a handful of slow requests can take the whole site down.
The rates are in `REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]` and count per process, like those of the API.
"""

import fcntl
import time
from collections.abc import Iterator
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from typing import Literal

from django.conf import settings
from django.http import HttpRequest
from django.utils.translation import gettext as _, ngettext
from rest_framework.request import Request
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from .errors import TooManyRequestsError

# Must stay below the number of gunicorn workers (3 in production), so that slow image servers or Gemini never hold
# all of them. It also bounds the memory: a decoded picture takes up to about 200 MB.
PICTURE_SLOTS = 2
_SLOT_POLL = 0.05


class _ScopeThrottle(SimpleRateThrottle):
    """Counts calls in one scope of DEFAULT_THROTTLE_RATES; `client` is a user ID, or None for the client's IP."""

    def __init__(self, scope: str, client: int | None) -> None:
        self.scope = scope
        self.client = client
        super().__init__()

    def get_cache_key(self, request: Request, view: APIView) -> str:
        """Count per user, or per client IP."""
        ident = self.get_ident(request) if self.client is None else self.client
        return self.cache_format % {"scope": self.scope, "ident": ident}


def _count(throttle: _ScopeThrottle, request: HttpRequest) -> None:
    if throttle.allow_request(Request(request), APIView()):
        return
    seconds = max(1, ceil(throttle.wait() or 0))
    if seconds < 60:
        message = ngettext(
            "Too many requests. Please try again in %(count)d second.",
            "Too many requests. Please try again in %(count)d seconds.", seconds,
        ) % {"count": seconds}
    else:
        minutes = ceil(seconds / 60)
        message = ngettext(
            "Too many requests. Please try again in %(count)d minute.",
            "Too many requests. Please try again in %(count)d minutes.", minutes,
        ) % {"count": minutes}
    raise TooManyRequestsError(message, retry_after=seconds)


def count_user_work(scope: Literal["import", "picture"], user_id: int) -> None:
    """Count one piece of work by the user; TooManyRequestsError when the user is over the scope's rate."""
    _count(_ScopeThrottle(scope, user_id), HttpRequest())


def count_shared_page(request: HttpRequest) -> None:
    """Count one view of a shared recipe by the client's IP; TooManyRequestsError when it is over the rate."""
    _count(_ScopeThrottle("shared_recipe", None), request)


@contextmanager
def picture_slot(*, wait: float = 0) -> Iterator[None]:
    """Hold one of the few slots for downloading, decoding or generating a picture.

    The slots are file locks, so all workers of a container share them, and the slot of a killed worker is free at
    once. Raises TooManyRequestsError when none gets free within `wait` seconds. Do not nest.
    """
    deadline = time.monotonic() + wait
    while True:
        for number in range(PICTURE_SLOTS):
            with open(Path(settings.PICTURE_SLOTS_DIR) / f"mampio-picture-{number}.lock", "w") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                yield
                return
        if time.monotonic() >= deadline:
            raise TooManyRequestsError(
                _("The server is busy with other pictures. Please try again in a moment."), retry_after=10
            )
        time.sleep(_SLOT_POLL)
