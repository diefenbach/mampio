"""The settings page of the web UI: planned meals, language, shopping setup, data and account."""

from typing import Any

from django.contrib.auth.mixins import LoginRequiredMixin
from django.forms.utils import ErrorList
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views import View

from accounts.models import User

from .authentication import signed_in_user
from .forms import PlannedMealsForm
from .services import planned_meals, set_planned_meals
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
        }
