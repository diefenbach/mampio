"""Mampio's allauth adapters: passkeys sign in on their own and never become a second factor, a fresh sign-in counts
as recent authentication, only the account that owns an email address is reached through it, a first Google or Apple
sign-in can wait in the session for the sign-up form, and no name or picture from Google or Apple is stored."""

import copy
import time
from typing import Any

from allauth.account import app_settings as account_settings
from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.internal.flows.login import get_authentication_records
from allauth.account.internal.flows.signup import send_unknown_account_mail
from allauth.core import context
from allauth.mfa.models import Authenticator
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialLogin
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AbstractUser
from django.db.models import Model
from django.db.models.expressions import DatabaseDefault
from django.http import HttpRequest, HttpResponse

from .email_ownership import owner_of_email

MFA_AUTHENTICATE_STAGE = "allauth.mfa.stages.AuthenticateStage"
# Set after a password sign-in of a user without a passkey; the next page asks the browser to save one quietly.
PASSKEY_UPGRADE_SESSION_KEY = "passkey_upgrade"
# What Google and Apple may tell about the person beyond the email address. Mampio needs none of it.
NAME_CLAIMS = {"name", "given_name", "family_name", "picture"}


def signed_in_recently(request: HttpRequest) -> bool:
    """Whether the session's last sign-in or confirmation of access is younger than the reauthentication timeout.

    allauth itself only counts confirmations of access; a sign-in proves the same, so it counts too
    (docs/adr/0011-passkeys.md).
    """
    user = request.user
    records = get_authentication_records(request, user) if isinstance(user, AbstractBaseUser) else []
    return bool(records) and time.time() - records[-1]["at"] < account_settings.REAUTHENTICATION_TIMEOUT


def has_passkey(user: AbstractBaseUser) -> bool:
    """Whether the user has added at least one passkey."""
    return Authenticator.objects.filter(user_id=user.pk, type=Authenticator.Type.WEBAUTHN).exists()


class AccountAdapter(DefaultAccountAdapter):
    """Leaves out allauth's MFA step, so a password or a Google/Apple sign-in never asks for the passkey too.

    With allauth.mfa installed, any passkey would otherwise count as a second factor (docs/adr/0011-passkeys.md).
    """

    def get_login_stages(self) -> list[str]:
        """Return allauth's login stages without the MFA authentication stage."""
        return [stage for stage in super().get_login_stages() if stage != MFA_AUTHENTICATE_STAGE]

    def is_reauthentication_required(self, *, app: str, **kwargs: Any) -> bool:
        """Skip confirming access for a few minutes after signing in, like after confirming it."""
        request = context.request
        if request is not None and signed_in_recently(request):
            return False
        return super().is_reauthentication_required(app=app, **kwargs)

    def post_login(self, request: HttpRequest, user: AbstractBaseUser, **kwargs: Any) -> HttpResponse:
        """Sign in as usual; after a password sign-in without a passkey, offer the browser to save one."""
        records = get_authentication_records(request, user)
        if records and records[-1]["method"] == "password" and not has_passkey(user):
            request.session[PASSKEY_UPGRADE_SESSION_KEY] = True
        return super().post_login(request, user, **kwargs)

    def send_password_reset_mail(self, user: AbstractBaseUser, email: str, context: dict[str, Any]) -> None:
        """Mail the reset link only to the owner of the address.

        allauth also calls this for an account that merely entered the address without confirming it; a link would
        let the address's real owner set that account's password and move in. They get the mail for an address
        without an account instead.
        """
        owner = owner_of_email(email)
        if owner == user:
            super().send_password_reset_mail(user, email, context)
        elif owner is None:
            send_unknown_account_mail(context["request"], email)


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    """Connects a first Google or Apple sign-in only to the account that owns its email address, lets allauth keep
    it in the session until the sign-up form is answered, and drops the name and picture a provider sends."""

    def populate_user(self, request: HttpRequest, sociallogin: SocialLogin, data: dict[str, Any]) -> AbstractBaseUser:
        """Take over only the email address, and drop the name and picture from the provider's stored answer.

        Mampio does not ask for them, but a token from an app build before 9 may carry them all the same. Every
        sign-in passes here before anything is saved.
        """
        account = sociallogin.account
        account.extra_data = {key: value for key, value in account.extra_data.items() if key not in NAME_CLAIMS}
        return super().populate_user(request, sociallogin, {"email": data.get("email")})

    def authenticate_by_email(self, sociallogin: SocialLogin) -> tuple[AbstractUser, str] | None:
        """Return the account that owns one of the provider's verified addresses, and that address.

        allauth also accepts an account that merely entered the address without confirming it. An attacker could
        so prepare an account in which the address's owner lands with their first sign-in.
        """
        for address in sociallogin.email_addresses:
            if address.verified and self.can_authenticate_by_email(sociallogin, address.email):
                owner = owner_of_email(address.email)
                if owner is not None:
                    return owner, address.email
        return None

    def serialize_instance(self, instance: Model) -> dict[str, Any]:
        """Serialize without the fields still waiting for their database default, which allauth cannot store as JSON.

        They get the default when the user is created, as for any other new user.
        """
        ready = copy.copy(instance)
        for name, value in vars(instance).items():
            if isinstance(value, DatabaseDefault):
                delattr(ready, name)
        return super().serialize_instance(ready)
