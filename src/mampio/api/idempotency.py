"""Idempotency keys for API writes (docs/sync.md, docs/adr/0012-native-app-sync-and-device-tokens.md).

A write (POST, PUT, PATCH, DELETE) with an `Idempotency-Key` header is carried out once per user and key; the
response is stored, and a retry with the same key, method, path and body gets it again with
`Idempotent-Replayed: true` instead of being carried out again. The exception is a request whose process was killed:
it leaves no response, so after ABANDONED_AFTER a retry is carried out, even if the killed one had already written.
"""

import hashlib
import json
import re
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework.exceptions import APIException
from rest_framework.permissions import SAFE_METHODS
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from mampio.authentication import signed_in_user
from mampio.models import IdempotencyRecord

HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotent-Replayed"
RETENTION = timedelta(days=30)
# Well above gunicorn's worker timeout of 30 seconds, so a request that is still running keeps its key.
ABANDONED_AFTER = timedelta(minutes=5)
_VALID_KEY = re.compile(r"[\x21-\x7e]{1,255}")


class IdempotencyError(APIException):
    """A request whose idempotency key cannot be used; `default_code` is the stable error code."""

    def __init__(self, detail: str, code: str, status_code: int) -> None:
        super().__init__(detail, code)
        self.status_code = status_code
        self.code = code


class _Replay(Exception):
    """Raised by IdempotencyMixin.initial to answer with a stored response instead of running the view."""

    def __init__(self, record: IdempotencyRecord) -> None:
        super().__init__(record.key)
        self.record = record


def _fingerprint(request: Request) -> str:
    """Hash what makes a request the same request: method, path with query, and body.

    A multipart upload (a recipe picture of up to 5 MB) counts by its content type and length instead of its body,
    which Django refuses to hold in memory beyond DATA_UPLOAD_MAX_MEMORY_SIZE.
    """
    digest = hashlib.sha256()
    for part in (request.method or "", request.get_full_path()):
        digest.update(part.encode())
        digest.update(b"\n")
    if request.content_type.startswith("multipart/"):
        digest.update(f"{request.content_type}\n{request.headers.get('Content-Length', '')}".encode())
    else:
        digest.update(request._request.body)
    return digest.hexdigest()


def _begin(request: Request, key: str) -> IdempotencyRecord:
    """Reserve the key for this request, or raise _Replay or IdempotencyError when it is taken."""
    user = signed_in_user(request)
    fingerprint = _fingerprint(request)
    now = timezone.now()
    user.idempotency_records.filter(created_at__lt=now - RETENTION).delete()
    # Of several retries at once, the unique constraint below lets one take over the key; the others get 409.
    user.idempotency_records.filter(
        key=key, status_code__isnull=True, created_at__lt=now - ABANDONED_AFTER
    ).delete()
    try:
        with transaction.atomic():
            return IdempotencyRecord.objects.create(user=user, key=key, fingerprint=fingerprint)
    except IntegrityError:
        record = IdempotencyRecord.objects.get(user=user, key=key)
    if record.status_code is None:
        raise IdempotencyError(
            _("A request with this idempotency key is still running. Try again shortly."),
            "idempotency_in_progress", 409,
        )
    if record.fingerprint != fingerprint:
        raise IdempotencyError(
            _("This idempotency key was already used for another request."), "idempotency_key_reused", 422
        )
    raise _Replay(record)


def _stored_body(data: Any) -> Any:
    """Turn response data (lazy translations, ReturnDicts) into plain JSON for storing."""
    return None if data is None else json.loads(JSONRenderer().render(data))


class IdempotencyMixin(APIView):
    """Honour `Idempotency-Key` on writes. Must come first among a view's bases, so a replayed response is
    returned exactly as stored."""

    _idempotency_record: IdempotencyRecord | None = None

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        """Authenticate as usual, then reserve the key or answer from the stored response."""
        self._idempotency_record = None
        super().initial(request, *args, **kwargs)
        key = request.headers.get(HEADER)
        if key is None or request.method in SAFE_METHODS:
            return
        if not _VALID_KEY.fullmatch(key):
            raise IdempotencyError(
                _("An idempotency key is 1 to 255 visible ASCII characters."), "invalid_idempotency_key", 400
            )
        self._idempotency_record = _begin(request, key)

    def handle_exception(self, exc: Exception) -> Response:
        """Answer a replay with the stored response and idempotency errors with their code; release the key when
        the view fails with an unhandled error, so the write can be retried."""
        if isinstance(exc, _Replay):
            return Response(exc.record.body, status=exc.record.status_code, headers={REPLAYED_HEADER: "true"})
        if isinstance(exc, IdempotencyError):
            return Response({"code": exc.code, "detail": str(exc.detail)}, status=exc.status_code)
        try:
            return super().handle_exception(exc)
        except Exception:
            self._release()
            raise

    def finalize_response(self, request: Request, response: Response, *args: Any, **kwargs: Any) -> Response:
        """Store the response for the reserved key; a server error releases the key instead."""
        record = self._idempotency_record
        if record is not None:
            if response.status_code >= 500:
                self._release()
            else:
                record.status_code = response.status_code
                record.body = _stored_body(response.data)
                record.save(update_fields=["status_code", "body"])
            self._idempotency_record = None
        return super().finalize_response(request, response, *args, **kwargs)

    def _release(self) -> None:
        if self._idempotency_record is not None:
            self._idempotency_record.delete()
            self._idempotency_record = None
