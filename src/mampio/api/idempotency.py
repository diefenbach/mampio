"""Idempotency keys for API writes (docs/sync.md, docs/adr/0016-idempotency-in-one-transaction-and-owner-lock.md).

A write (POST, PUT, PATCH, DELETE) with an `Idempotency-Key` header is carried out once per user and key; the
response is stored, and a retry with the same key, method, path and body gets it again with
`Idempotent-Replayed: true` instead of being carried out again. The key, the write and the stored response are
committed in one transaction, so a request that fails or is killed leaves either all of them or nothing.
"""

import hashlib
import json
import re
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.http.response import HttpResponseBase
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
    """Take the key for this request, or raise _Replay or IdempotencyError when it was used before.

    Must run in the transaction of the request. While another request with the key is running, the insert waits for
    its transaction to end, and then finds the stored response or, after a rollback, the key free.
    """
    user = signed_in_user(request)
    fingerprint = _fingerprint(request)
    user.idempotency_records.filter(created_at__lt=timezone.now() - RETENTION).delete()
    # Only versions before ADR 0016 committed a key without a response; their request was killed.
    user.idempotency_records.filter(key=key, status_code__isnull=True).delete()
    try:
        with transaction.atomic():
            return IdempotencyRecord.objects.create(user=user, key=key, fingerprint=fingerprint)
    except IntegrityError:
        record = IdempotencyRecord.objects.get(user=user, key=key)
    if record.fingerprint != fingerprint:
        raise IdempotencyError(
            _("This idempotency key was already used for another request."), "idempotency_key_reused", 422
        )
    raise _Replay(record)


def _stored_body(data: Any) -> Any:
    """Turn response data (lazy translations, ReturnDicts) into plain JSON for storing."""
    return None if data is None else json.loads(JSONRenderer().render(data))


def _try_again(response: HttpResponseBase) -> bool:
    """Tell whether the same request may succeed later (server error, 429), so its key must stay free."""
    return response.status_code >= 500 or response.status_code == 429


class IdempotencyMixin(APIView):
    """Honour `Idempotency-Key` on writes. Must come first among a view's bases, so a replayed response is
    returned exactly as stored.

    A view with this mixin must not call slow external services before the commit: its transaction, with the row
    locks of its writes, stays open until the response is stored.
    """

    _idempotency_record: IdempotencyRecord | None = None

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
        """Run a write that has a key in one transaction with its key and stored response; undo it all when the
        view answers with a server error or "try again later"."""
        self._idempotency_record = None
        if HEADER not in request.headers or request.method in SAFE_METHODS:
            return super().dispatch(request, *args, **kwargs)
        with transaction.atomic():
            response = super().dispatch(request, *args, **kwargs)
            if _try_again(response):
                transaction.set_rollback(True)
        record = self._idempotency_record
        if record is not None and isinstance(response, Response) and response.status_code < 300:
            data = self.data_after_commit(response)
            if data is not response.data:
                response.data = data
                # Not save(): the account, and the record with it, may have been deleted since the commit.
                IdempotencyRecord.objects.filter(pk=record.pk).update(body=_stored_body(data))
        return response

    def data_after_commit(self, response: Response) -> Any:
        """Return the data of a successful response once its write is committed.

        A view whose service finishes work after the commit overrides this to return data with the outcome. Until
        then, and if the process dies in between, a retry gets the data as of the commit.
        """
        return response.data

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        """Authenticate as usual, then take the key or answer from the stored response."""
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
        """Answer a replay with the stored response and idempotency errors with their code."""
        if isinstance(exc, _Replay):
            return Response(exc.record.body, status=exc.record.status_code, headers={REPLAYED_HEADER: "true"})
        if isinstance(exc, IdempotencyError):
            return Response({"code": exc.code, "detail": str(exc.detail)}, status=exc.status_code)
        return super().handle_exception(exc)

    def finalize_response(self, request: Request, response: Response, *args: Any, **kwargs: Any) -> Response:
        """Store the response with the key, still in the transaction of the write."""
        record = self._idempotency_record
        if record is not None and not _try_again(response):
            record.status_code = response.status_code
            record.body = _stored_body(response.data)
            record.save(update_fields=["status_code", "body"])
        return super().finalize_response(request, response, *args, **kwargs)
