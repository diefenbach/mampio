"""allauth.headless token strategy for the native app: next to allauth's session token, every sign-in gets a
device access token for the REST API (docs/adr/0012-native-app-sync-and-device-tokens.md)."""

from allauth.headless.tokens.strategies.sessions import SessionTokenStrategy
from django.http import HttpRequest

from .models import DeviceToken, User

DEVICE_NAME_HEADER = "X-Device-Name"
ISSUED_ATTRIBUTE = "_mampio_device_token"


class DeviceTokenStrategy(SessionTokenStrategy):
    """allauth's session tokens, plus a DeviceToken as the access token of each completed sign-in."""

    def create_access_token(self, request: HttpRequest) -> str | None:
        """Issue a device token for the signed-in user, named by the optional X-Device-Name header.

        allauth calls this for the response that completes a sign-in. A passkey sign-in builds that response
        twice (once in allauth's post_login, which is then discarded), so the token is issued once per request.
        """
        user = request.user
        if not isinstance(user, User):
            return None
        issued = getattr(request, ISSUED_ATTRIBUTE, None)
        if issued is None:
            issued = DeviceToken.issue(user, request.headers.get(DEVICE_NAME_HEADER, ""))
            setattr(request, ISSUED_ATTRIBUTE, issued)
        return issued
