"""Authentication helpers: Bearer tokens for API and MCP, and the typed user of a signed-in request."""

from django.core.exceptions import PermissionDenied
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.plumbing import build_bearer_security_scheme_object
from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from accounts.models import ApiToken, DeviceToken, User


class BearerTokenAuthentication(TokenAuthentication):
    """A token sent as the standard `Authorization: Bearer <token>` (RFC 6750).

    Accepts the user's personal token (docs/adr/0005-personal-api-token.md) and the access tokens of signed-in
    app devices, which start with `mpa_` (docs/adr/0012-native-app-sync-and-device-tokens.md). For a device token,
    `request.auth` is a DeviceAccessToken, so views can tell the two apart.
    """

    keyword = "Bearer"

    def authenticate_credentials(self, key: str) -> tuple[User, object]:
        """Return the user and token for a personal or device token; raises AuthenticationFailed otherwise."""
        is_device = key.startswith(DeviceToken.PREFIX)
        user = DeviceToken.user_for_key(key) if is_device else ApiToken.user_for_key(key)
        if user is None:
            raise AuthenticationFailed(_("Invalid token."))
        return user, DeviceAccessToken(key) if is_device else key


class DeviceAccessToken(str):
    """The device access token a request was authenticated with (`request.auth`)."""


class BearerTokenScheme(OpenApiAuthenticationExtension):
    """Document BearerTokenAuthentication as HTTP bearer instead of drf-spectacular's `Token` API key."""

    target_class = BearerTokenAuthentication
    name = "bearerAuth"
    priority = 1

    def get_security_definition(self, auto_schema):
        """Describe the scheme as HTTP bearer for the OpenAPI schema."""
        return build_bearer_security_scheme_object(header_name="AUTHORIZATION", token_prefix="Bearer")


def signed_in_user(request: HttpRequest | Request) -> User:
    """Return the Mampio user of a request behind a login, or refuse it with 403.

    Django types `request.user` as any user or `AnonymousUser`; views behind `LoginRequiredMixin` or DRF's
    `IsAuthenticated` always have a `User`. This narrows the type and fails loudly if that ever stops being true.
    """
    user = request.user
    if not isinstance(user, User):
        raise PermissionDenied
    return user
