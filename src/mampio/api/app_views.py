"""REST endpoints for the native app: revoking the device's access token (docs/sync.md)."""

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from mampio.authentication import signed_in_user
from mampio.services import revoke_device_token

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
