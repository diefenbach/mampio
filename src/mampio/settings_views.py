"""The settings and help pages of the web UI: planned meals, language, shopping setup, data, API access,
sign-in, account, and how to connect an assistant."""

from typing import Any

from allauth.mfa.models import Authenticator
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth.mixins import LoginRequiredMixin
from django.forms.utils import ErrorList
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User

from .authentication import signed_in_user
from .forms import PlannedMealsForm
from .services import api_token, create_api_token, planned_meals, revoke_api_token, set_planned_meals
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
            **api_context(user),
            **sign_in_context(user),
        }


def sign_in_context(user: User) -> dict[str, Any]:
    """The user's connected Google and Apple accounts and passkeys, for the sign-in card."""
    return {
        "social_accounts": SocialAccount.objects.filter(user=user).order_by("provider", "pk"),
        "passkeys": Authenticator.objects.filter(user=user, type=Authenticator.Type.WEBAUTHN).order_by("pk"),
    }


def api_context(user: User, *, revealed: bool = False) -> dict[str, Any]:
    """The user's personal token for the API card; `revealed` shows it right away, as after creating it."""
    return {"api_token": api_token(user), "api_token_revealed": revealed}


class HelpView(LoginRequiredMixin, TemplateView):
    """The help page; its first section shows how to connect an AI assistant or a script.

    The connection snippets hold the user's token only once the user reveals it on the page; without a token
    they show a placeholder and point to the settings, where the token is managed.
    """

    template_name = "mampio/help.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        """Add the user's token and the addresses an API client or an MCP assistant connects to."""
        request = self.request
        return {
            **super().get_context_data(**kwargs),
            "api_token": api_token(signed_in_user(request)),
            "api_base_url": request.build_absolute_uri(reverse("swagger-ui")),
            "chatgpt_schema_url": request.build_absolute_uri(reverse("api-schema-chatgpt")),
            "mcp_url": request.build_absolute_uri("/mcp"),
        }


class ApiTokenView(LoginRequiredMixin, View):
    """Create (or replace) and delete the signed-in user's personal API and MCP token.

    `action=create` replaces any existing token, which stops working at once; `action=revoke` deletes it.
    An HTMX request gets back only the API card, with a new token shown; otherwise the settings page reloads.
    """

    def post(self, request: HttpRequest) -> HttpResponse:
        """Run the chosen token action for the signed-in user; an unknown action changes nothing."""
        user = signed_in_user(request)
        action = request.POST.get("action")
        if action == "create":
            create_api_token(user)
        elif action == "revoke":
            revoke_api_token(user)
        if request.headers.get("HX-Request") == "true":
            context = api_context(user, revealed=action == "create")
            return render(request, "mampio/settings.html#api_card", context)
        return redirect(f"{reverse('mampio:settings')}#settings-api")
