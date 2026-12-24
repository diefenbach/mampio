"""The settings and help pages of the web UI: planned meals, language, shopping setup, data, API access,
sign-in (with the signed-in app devices), account, and how to connect an assistant."""

from typing import Any

from allauth.account.adapter import get_adapter
from allauth.account.internal.flows.reauthentication import is_reauthentication_required, suspend_request
from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.forms.utils import ErrorList
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User

from .authentication import signed_in_user
from .forms import PlannedMealsForm
from .errors import ObjectNotFoundError
from .services import (
    api_token,
    create_api_token,
    planned_meals,
    revoke_api_token,
    set_planned_meals,
    sign_out_device,
)
from .views import return_list_for


class SettingsView(LoginRequiredMixin, View):
    """Show the settings cards and save which meals the user plans.

    An HTMX request gets back only the meals card. `?list=<id>` of one of the user's lists is passed on to
    the articles and departments links, so their editors return to that list.
    """

    template_name = "mampio/settings.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        """Show all settings cards with the user's current meals checked."""
        return render(request, self.template_name, self._context(request, signed_in_user(request)))

    def post(self, request: HttpRequest) -> HttpResponse:
        """Save the chosen meals; no meal or an unknown one shows an error and keeps the stored meals."""
        user = signed_in_user(request)
        submitted = PlannedMealsForm(request.POST)
        saved = submitted.is_valid()
        if saved:
            set_planned_meals(user, submitted.cleaned_data["meals"])
        context = self._context(request, user, saved=saved, errors=submitted.errors.get("meals"))
        if request.headers.get("HX-Request") == "true":
            # HTMX swaps only successful responses by default, so the card with its error comes back as 200.
            return render(request, f"{self.template_name}#meals_card", context)
        return render(request, self.template_name, context, status=200 if saved else 422)

    def _context(
        self, request: HttpRequest, user: User, *, saved: bool = False, errors: ErrorList | None = None
    ) -> dict[str, Any]:
        return {
            "meals_form": PlannedMealsForm(initial={"meals": planned_meals(user)}),
            "meals_saved": saved,
            "meals_errors": errors or [],
            "return_list": return_list_for(request),
            **api_context(request, user),
            **sign_in_context(user),
        }


def sign_in_context(user: User) -> dict[str, Any]:
    """The user's connected Google and Apple accounts, passkeys and signed-in app devices, for the sign-in card."""
    return {
        "social_accounts": SocialAccount.objects.filter(user=user).order_by("provider", "pk"),
        "passkeys": Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN).order_by("pk"),
        "devices": user.device_tokens.order_by("-created_at", "-pk"),
    }


class DeviceSignOutView(LoginRequiredMixin, View):
    """Sign one of the user's app devices out of the API by deleting its access token (POST only)."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Delete the device's token and return to the sign-in card; another user's device answers 404."""
        try:
            sign_out_device(signed_in_user(request), pk)
        except ObjectNotFoundError:
            raise Http404 from None
        return redirect(f"{reverse('mampio:settings')}#settings-sign-in")


def needs_confirmation(request: HttpRequest) -> bool:
    """Whether the user must confirm access (password or emailed code) before creating or reading their token.

    Not for a few minutes after signing in or confirming (accounts.adapter.AccountAdapter).
    """
    return is_reauthentication_required(request, app="allauth.account")


def api_context(request: HttpRequest, user: User, *, revealed: bool = False) -> dict[str, Any]:
    """The user's personal token for the API card; `revealed` shows it right away, as after creating it.

    With `api_token_locked` the templates must leave the token out of the page until access is confirmed.
    """
    return {
        "api_token": api_token(user),
        "api_token_revealed": revealed,
        "api_token_locked": needs_confirmation(request),
    }


class HelpView(LoginRequiredMixin, TemplateView):
    """The help page; its first section shows how to connect an AI assistant or a script.

    The connection snippets hold the user's token only once the user reveals it on the page; without a token
    they show a placeholder and point to the settings, where the token is managed.
    """

    template_name = "mampio/help.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the user's token, the addresses an API client or an MCP assistant connects to, and the user's
        daily limit of generated pictures (0, or None without a Gemini key, hides those texts)."""
        request = self.request
        user = signed_in_user(request)
        return {
            **super().get_context_data(**kwargs),
            **api_context(request, user),
            "api_base_url": request.build_absolute_uri(reverse("swagger-ui")),
            "chatgpt_schema_url": request.build_absolute_uri(reverse("api-schema-chatgpt")),
            "mcp_url": request.build_absolute_uri("/mcp"),
            "generated_picture_limit": user.generated_pictures_per_day if settings.GEMINI_API_KEY else None,
        }


class ApiTokenView(LoginRequiredMixin, View):
    """Create (or replace) and delete the signed-in user's personal API and MCP token.

    `action=create` replaces any existing token, which stops working at once, and first asks the user to confirm
    access when the sign-in is older than a few minutes; `action=revoke` deletes it and never asks.
    An HTMX request gets back only the API card, with a new token shown; otherwise the settings page reloads.
    """

    def post(self, request: HttpRequest) -> HttpResponse:
        """Run the chosen token action for the signed-in user; an unknown action changes nothing."""
        user = signed_in_user(request)
        action = request.POST.get("action")
        if action == "create":
            if needs_confirmation(request):
                return self._confirm_first(request)
            create_api_token(user)
        elif action == "revoke":
            revoke_api_token(user)
        if request.headers.get("HX-Request") == "true":
            context = api_context(request, user, revealed=action == "create")
            return render(request, "mampio/settings.html#api_card", context)
        return redirect(f"{reverse('mampio:settings')}#settings-api")

    def _confirm_first(self, request: HttpRequest) -> HttpResponse:
        """Send the browser to confirm access; allauth then repeats this request, which ends on the settings page.

        Not allauth's ReauthenticationRequired: its redirect would load the confirmation page into the card.
        """
        methods = get_adapter().get_reauthentication_methods(signed_in_user(request))
        if not methods:
            raise PermissionDenied
        # Repeated as a plain request: the answer is then a whole page, not only the card.
        htmx = request.META.pop("HTTP_HX_REQUEST", None) == "true"
        response = suspend_request(request, methods[0]["url"])
        return HttpResponse(headers={"HX-Redirect": response.url}) if htmx else response
