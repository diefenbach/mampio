"""Revokes Mampio's access to a user's Apple Account when they delete their account (App Store guideline 5.1.1(v),
docs/adr/0023-apple-tokens-are-revoked-on-account-deletion.md)."""

import logging
from collections.abc import Sequence

import jwt
import requests
from allauth.socialaccount.adapter import get_adapter
from allauth.socialaccount.models import SocialAccount
from allauth.socialaccount.providers.apple.client import AppleOAuth2Client
from django.http import HttpRequest

logger = logging.getLogger(__name__)

TOKEN_URL = "https://appleid.apple.com/auth/token"
REVOKE_URL = "https://appleid.apple.com/auth/revoke"
# Holds the refresh token of a web sign-in with Apple (accounts.signals).
APPLE_REFRESH_TOKEN_SESSION_KEY = "apple_refresh_token"


def revoke_apple_access(accounts: Sequence[SocialAccount], *, authorization_code: str = "", refresh_token: str = "") -> bool:
    """Revoke Mampio's access to the given Apple accounts and return whether nothing is left for the user to do.

    `authorization_code` is a fresh code from the native app; a code of an Apple account that is not among `accounts`
    revokes nothing. `refresh_token` comes from a web sign-in. The accounts may already be deleted from the database.
    Never raises: every failure is logged, without tokens or personal data. Asks Apple over the network, so call it
    outside a transaction.
    """
    if not accounts:
        return True
    revoked = 0
    try:
        if authorization_code:
            revoked += _revoke_code(authorization_code, {account.uid for account in accounts})
        if refresh_token:
            revoked += _revoke(refresh_token, native=False)
    except Exception:
        # The account is already gone: whatever goes wrong here must not turn its deletion into an error. An
        # unreachable Apple also ends up here, so the user waits for one timeout only.
        logger.exception("Revoking the Apple tokens of a deleted account failed")
    return revoked >= len(accounts)


def _revoke_code(code: str, uids: set[str]) -> bool:
    """Exchange the app's authorization code for a refresh token and revoke that, if it belongs to one of `uids`."""
    answer = _ask_apple(TOKEN_URL, native=True, grant_type="authorization_code", code=code)
    if answer is None:
        return False
    tokens = answer.json()
    # The token comes straight from Apple over TLS, so its signature needs no check.
    if jwt.decode(tokens["id_token"], options={"verify_signature": False})["sub"] not in uids:
        logger.warning("The Apple authorization code belongs to another Apple account; not revoked")
        return False
    return _revoke(tokens["refresh_token"], native=True)


def _revoke(refresh_token: str, *, native: bool) -> bool:
    return _ask_apple(REVOKE_URL, native=native, token=refresh_token, token_type_hint="refresh_token") is not None


def _ask_apple(url: str, *, native: bool, **data: str) -> requests.Response | None:
    """Post to Apple as the app (bundle ID) or the web (Services ID); log a refusal and return None for it.

    Codes and tokens work only with the client they were issued to. Both clients sign with the web app's key.
    """
    adapter = get_adapter()
    # allauth uses the request only to pick apps per site, which Mampio does not have.
    request = HttpRequest()
    app = adapter.get_app(request, "apple")
    client_id = app.client_id
    if native:
        client_id = next(app.client_id for app in adapter.list_apps(request, "apple") if app.settings.get("hidden"))
    client = AppleOAuth2Client(request, client_id, app.secret, "POST", TOKEN_URL, "")
    data |= {"client_id": client_id, "client_secret": client.generate_client_secret()}
    with adapter.get_requests_session() as session:
        response = session.request("POST", url, data=data)
    if response.ok:
        return response
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        error = None
    logger.warning("Apple refused %s: HTTP %s, %s", url, response.status_code, error)
    return None
