"""Signal handlers of the accounts app, connected in AccountsConfig.ready
(docs/adr/0020-a-new-password-ends-every-other-access.md)."""

from allauth.account.adapter import get_adapter
from allauth.account.models import EmailAddress
from allauth.account.signals import password_reset
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from django.contrib import messages
from django.db import transaction
from django.dispatch import receiver
from django.http import HttpRequest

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
