"""What Mampio adds to every sign-up form (ACCOUNT_SIGNUP_FORM_CLASS): the age, and which addresses are taken.

A module of its own: allauth imports it while it defines the forms that accounts.forms builds on.
"""

from typing import Any

from django import forms
from django.contrib.auth.base_user import AbstractBaseUser
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from .email_ownership import email_is_taken


class AgeConfirmationForm(forms.Form):
    """Asks for the minimum age of the terms of use; without it no account is created.

    allauth derives all its sign-up forms from this class: email, Google and Apple on the web, and both in the
    app's headless API. The answer is not stored.
    """

    # allauth would otherwise put the box above the passwords.
    field_order = ["email", "password1", "password2", "at_least_18"]

    at_least_18 = forms.BooleanField(
        label=_("I confirm that I am at least 18 years old."),
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def clean(self) -> dict[str, Any]:
        """Let the owner of an address sign up although another account entered it without confirming it.

        allauth sets `account_already_exists` for such an address too and would only mail that there is an account.
        """
        cleaned_data = super().clean() or self.cleaned_data
        email = cleaned_data.get("email")
        if email and not email_is_taken(email):
            self.account_already_exists = False
        return cleaned_data

    def signup(self, request: HttpRequest, user: AbstractBaseUser) -> None:
        """Do nothing more with the new user; allauth requires this hook."""
