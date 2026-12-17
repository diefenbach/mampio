"""Account forms that replace allauth's defaults through ACCOUNT_FORMS."""

from typing import Any

from allauth.account.forms import LoginForm


class PasskeyAutofillLoginForm(LoginForm):
    """allauth's sign-in form whose email field also offers saved passkeys in the browser's autofill.

    The `webauthn` token lets the browser list passkeys there while mampio/passkey-autofill.js waits for one
    (WebAuthn conditional mediation).
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["login"].widget.attrs["autocomplete"] = "username webauthn"
