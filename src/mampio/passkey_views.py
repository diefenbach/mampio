"""Adding a passkey without leaving the page: the browser fetches creation options here and sends back the new
credential. Used by the silent upgrade after a password sign-in and by the home page's one-click hint."""

import json
import logging

from allauth.account.internal.flows.reauthentication import is_reauthentication_required
from allauth.mfa.webauthn.forms import AddWebAuthnForm
from allauth.mfa.webauthn.internal import auth, flows
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, JsonResponse
from django.urls import reverse
from django.views import View

from accounts.adapter import PASSKEY_UPGRADE_SESSION_KEY, has_passkey

from .authentication import signed_in_user
from .validation import parse_json

logger = logging.getLogger(__name__)


class PasskeyCreateView(LoginRequiredMixin, View):
    """GET returns WebAuthn creation options, POST stores the credential the browser made from them.

    Only for users without a passkey (409 otherwise) and only shortly after signing in or confirming access
    (403 with the add page, which confirms access first, otherwise). An invalid credential answers 400.
    """

    def dispatch(self, request: HttpRequest, *args: object, **kwargs: object):
        """Refuse users who already have a passkey or whose sign-in is too old."""
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        request.session.pop(PASSKEY_UPGRADE_SESSION_KEY, None)
        if has_passkey(signed_in_user(request)):
            return JsonResponse({"error": "You already have a passkey."}, status=409)
        if is_reauthentication_required(request, app="allauth.mfa"):
            return JsonResponse({"reauthenticate": reverse("mfa_add_webauthn")}, status=403)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request: HttpRequest) -> JsonResponse:
        """Start a registration of a passkey that signs in on its own (a resident, user-verified key)."""
        return JsonResponse({"creation_options": auth.begin_registration(signed_in_user(request), True)})

    def post(self, request: HttpRequest) -> JsonResponse:
        """Verify the credential against the started registration and store it under a generated name."""
        try:
            credential = parse_json(request.body)["credential"]
        except (ValueError, KeyError, TypeError):
            return JsonResponse({"error": "Expected {\"credential\": ...}."}, status=400)
        form = AddWebAuthnForm(
            data={"passwordless": "on", "credential": json.dumps(credential)}, user=signed_in_user(request)
        )
        try:
            valid = form.is_valid()
        except (ValueError, TypeError, KeyError) as error:
            # fido2 raises on malformed credentials before the form can turn it into an error.
            logger.warning("Refused a malformed passkey credential: %s", error)
            return JsonResponse({"error": "Invalid credential."}, status=400)
        if not valid:
            logger.warning("Refused a passkey credential: %s", form.errors.as_json())
            return JsonResponse({"error": "Invalid credential."}, status=400)
        authenticator, _recovery_codes = flows.add_authenticator(
            request, name=form.cleaned_data["name"], credential=form.cleaned_data["credential"]
        )
        return JsonResponse({"name": authenticator.wrap().name}, status=201)
