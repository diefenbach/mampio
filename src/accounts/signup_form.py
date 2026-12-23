"""The fields Mampio adds to every sign-up form (ACCOUNT_SIGNUP_FORM_CLASS).

A module of its own: allauth imports it while it defines the forms that accounts.forms builds on.
"""

from django import forms
from django.contrib.auth.base_user import AbstractBaseUser
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _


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

    def signup(self, request: HttpRequest, user: AbstractBaseUser) -> None:
        """Do nothing more with the new user; allauth requires this hook."""
