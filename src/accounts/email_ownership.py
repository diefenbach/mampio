"""Which account an email address belongs to. Anyone can enter any address in their own account; it is theirs only once
they confirmed it (docs/adr/0017-one-email-address-per-account.md)."""

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from rest_framework.authtoken.models import Token

from .models import DeviceToken, User


def owner_of_email(email: str) -> User | None:
    """Return the account that confirmed the address, or else the account that was signed up with it and never used.

    Whoever proves to own the address may finish such a sign-up; without this, anyone could block an address by
    signing up with it. The caller must replace the password: allauth does so for a Google or Apple sign-in, and a
    reset does by itself.
    """
    confirmed = User.objects.filter(emailaddress__email=email.lower(), emailaddress__verified=True).first()
    if confirmed is not None:
        return confirmed
    unused = User.objects.filter(email__iexact=email, last_login=None).first()
    return None if unused is None or has_way_in(unused) else unused


def has_way_in(user: User) -> bool:
    """Whether anything but the password opens the account: a Google or Apple account, a token, or a passkey."""
    return any(
        model.objects.filter(user=user).exists() for model in (SocialAccount, Token, DeviceToken, Authenticator)
    )


def email_is_taken(email: str) -> bool:
    """Whether a new account cannot use the address: it is another account's confirmed or sign-in address."""
    return (
        EmailAddress.objects.filter(email=email.lower(), verified=True).exists()
        or User.objects.filter(email__iexact=email).exists()
    )
