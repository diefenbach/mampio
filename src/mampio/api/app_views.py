"""REST endpoints for the native app: revoking the device's access token and deleting the account
(docs/sync.md)."""

from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from mampio.authentication import signed_in_user
from mampio.errors import ServiceError
from mampio.forms import DeleteAccountForm
from mampio.services import delete_account, revoke_device_token

from .views import ServiceErrorsMixin


class DeviceTokenView(ServiceErrorsMixin):
    """The access token of the app device that sends the request."""

    @extend_schema(summary="Revoke this device's access token", request=None, responses={204: None})
    def delete(self, request: Request) -> Response:
        """Revoke the device access token the request was made with; other devices stay signed in.

        A request made with the personal API token or a session is refused with 400 and changes nothing.
        """
        revoke_device_token(signed_in_user(request), str(request.auth or ""))
        return Response(status=status.HTTP_204_NO_CONTENT)


class AccountDeleteView(ServiceErrorsMixin):
    """Delete the signed-in account, as Settings → Delete account does on the web."""

    @extend_schema(
        summary="Delete the account",
        request=inline_serializer("AccountDeleteRequest", {"confirmation": serializers.CharField()}),
        responses={204: None},
    )
    def post(self, request: Request) -> Response:
        """Delete the account and everything in it after the same confirmation as on the web.

        `confirmation` is the current password, or the account's email address when it has no password. A
        wrong confirmation answers 400 and deletes nothing.
        """
        user = signed_in_user(request)
        data = request.data if isinstance(request.data, dict) else {}
        form = DeleteAccountForm({"confirmation": data.get("confirmation", "")}, user=user)
        if not form.is_valid():
            raise ServiceError(form.errors["confirmation"][0], field="confirmation")
        delete_account(user)
        return Response(status=status.HTTP_204_NO_CONTENT)
