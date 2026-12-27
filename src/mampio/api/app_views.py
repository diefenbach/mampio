"""REST endpoints for the native app: revoking the device's access token, the account and its deletion, and
the change feed (docs/sync.md)."""

from allauth.socialaccount.models import SocialAccount
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from mampio.authentication import signed_in_user
from mampio.errors import ServiceError
from mampio.forms import DeleteAccountForm, delete_confirmation
from mampio.services import (
    CursorExpiredError,
    delete_account,
    parse_sync_cursor,
    revoke_device_token,
    sync_changes,
    sync_text_size,
)

from .idempotency import IdempotencyMixin
from .views import LargeReadMixin, ServiceErrorsMixin


class DeviceTokenView(IdempotencyMixin, ServiceErrorsMixin):
    """The access token of the app device that sends the request."""

    @extend_schema(summary="Revoke this device's access token", request=None, responses={204: None})
    def delete(self, request: Request) -> Response:
        """Revoke the device access token the request was made with; other devices stay signed in.

        A request made with the personal API token or a session is refused with 400 and changes nothing.
        """
        revoke_device_token(signed_in_user(request), str(request.auth or ""))
        return Response(status=status.HTTP_204_NO_CONTENT)


class AccountView(ServiceErrorsMixin):
    """What the app needs to know about the signed-in account before it deletes it."""

    @extend_schema(
        summary="What deleting the account needs",
        responses={200: inline_serializer("Account", {
            "apple_connected": serializers.BooleanField(),
            "delete_confirmation": serializers.ChoiceField(choices=["password", "email", "word"]),
        })},
    )
    def get(self, request: Request) -> Response:
        """Tell whether Sign in with Apple is connected, so the app gets a fresh code for deleting the account, and
        what confirms the deletion: the password, the email address or the word (`DELETE` or `LÖSCHEN`).
        """
        user = signed_in_user(request)
        connected = SocialAccount.objects.filter(user=user, provider="apple").exists()
        return Response({"apple_connected": connected, "delete_confirmation": delete_confirmation(user)})


class AccountDeleteView(ServiceErrorsMixin):
    """Delete the signed-in account, as Settings → Delete account does on the web.

    Ignores `Idempotency-Key`: the stored responses and the access token go with the account, so nothing could be
    replayed.
    """

    @extend_schema(
        summary="Delete the account",
        request=inline_serializer("AccountDeleteRequest", {
            "confirmation": serializers.CharField(),
            "apple_authorization_code": serializers.CharField(required=False),
        }),
        responses={204: None},
    )
    def post(self, request: Request) -> Response:
        """Delete the account and everything in it after the same confirmation as on the web.

        `confirmation` is the current password, or the account's email address when it has no password.
        An account without a password whose address is an Apple relay address (`@privaterelay.appleid.com`) can send
        the word `DELETE` or `LÖSCHEN` instead of the address. A wrong confirmation answers 400 and deletes nothing. `apple_authorization_code` is a fresh code from
        Sign in with Apple, used to revoke Mampio's access there; without a usable one the account is deleted all
        the same.
        """
        user = signed_in_user(request)
        data = request.data if isinstance(request.data, dict) else {}
        form = DeleteAccountForm({"confirmation": data.get("confirmation", "")}, user=user)
        if not form.is_valid():
            raise ServiceError(form.errors["confirmation"][0], field="confirmation")
        code = data.get("apple_authorization_code")
        delete_account(user, apple_authorization_code=code if isinstance(code, str) else "")
        return Response(status=status.HTTP_204_NO_CONTENT)


class SyncChangesView(IdempotencyMixin, LargeReadMixin, ServiceErrorsMixin):
    """The app's change feed (docs/sync.md)."""

    @extend_schema(
        summary="Changes since a cursor",
        parameters=[OpenApiParameter("since", OpenApiTypes.STR, required=False,
                                     description="The cursor of the previous response; omit for everything.")],
        responses={200: OpenApiTypes.OBJECT},
    )
    def get(self, request: Request) -> Response:
        """Return the user's records changed since `since` and the deletions since; everything without it.

        An unreadable cursor answers 400 `invalid_cursor`, one older than the tombstones 410 `cursor_expired`.
        Many changed recipes make a large read: 429 with `Retry-After` while another one runs.
        """
        user = signed_in_user(request)
        since = request.query_params.get("since")
        try:
            moment = None if since is None else parse_sync_cursor(since)
            self.limit_large_read(sync_text_size(user, moment))
            data = sync_changes(user, moment, absolute_url=request.build_absolute_uri)
        except CursorExpiredError as error:
            return Response({"code": error.code, "detail": str(error)}, status=status.HTTP_410_GONE)
        return Response(data)
