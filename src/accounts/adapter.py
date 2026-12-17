"""Mampio's allauth account adapter: passkeys sign in on their own and never become a second factor."""

from allauth.account.adapter import DefaultAccountAdapter

MFA_AUTHENTICATE_STAGE = "allauth.mfa.stages.AuthenticateStage"


class AccountAdapter(DefaultAccountAdapter):
    """Leaves out allauth's MFA step, so a password or a Google/Apple sign-in never asks for the passkey too.

    With allauth.mfa installed, any passkey would otherwise count as a second factor (docs/adr/0011-passkeys.md).
    """

    def get_login_stages(self) -> list[str]:
        """Return allauth's login stages without the MFA authentication stage."""
        return [stage for stage in super().get_login_stages() if stage != MFA_AUTHENTICATE_STAGE]
