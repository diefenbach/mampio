"""Signal handlers of the accounts app, connected in AccountsConfig.ready
(docs/adr/0020-a-new-password-ends-every-other-access.md, docs/adr/0023-apple-tokens-are-revoked-on-account-deletion.md)."""

from allauth.account.adapter import get_adapter
from allauth.account.models import EmailAddress
from allauth.account.signals import password_reset, user_logged_in
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib import messages
from django.db import transaction
from django.dispatch import receiver
from django.http import HttpRequest

from .apple import APPLE_REFRESH_TOKEN_SESSION_KEY
from .models import User


@receiver(password_reset, dispatch_uid="accounts.remove_other_sign_ins")
def remove_other_sign_ins(sender: type[User], request: HttpRequest, user: User, **kwargs: object) -> None:
    """After a password reset, remove the passkeys, the connected Google and Apple accounts and pending addresses.

    A reset is what people do after a break-in, and the intruder may have added any of them. The account always
    keeps a way in: allauth sends this signal once the new password is saved, and a confirmed address, or the only
    one, stays. The owner's own Google or Apple account with the same address connects again at the next sign-in.
    User.save already deleted the tokens. The user is told when a passkey or connected account went.
    """
    with transaction.atomic():
        passkeys, _details = Authenticator.objects.filter(user=user).delete()
        connected, _details = SocialAccount.objects.filter(user=user).delete()
        addresses = EmailAddress.objects.filter(user=user)
        if addresses.filter(verified=True).exists():
            addresses.filter(verified=False).delete()
    if passkeys or connected:
        get_adapter().add_message(request, messages.WARNING, "account/messages/sign_ins_removed.txt")


@receiver(user_logged_in, dispatch_uid="accounts.keep_apple_refresh_token")
def keep_apple_refresh_token(
    sender: type[User], request: HttpRequest, sociallogin: SocialLogin | None = None, **kwargs: object
) -> None:
    """Keep the refresh token of a web sign-in with Apple in the session, for revoking it when the account is deleted.

    Only there: it goes with the session, and nothing else needs it. A sign-in in the app brings no token.
    """
    if sociallogin and sociallogin.account.provider == "apple" and sociallogin.token:
        request.session[APPLE_REFRESH_TOKEN_SESSION_KEY] = sociallogin.token.token_secret
