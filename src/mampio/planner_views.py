"""Views of the weekly meal planner."""

from datetime import date, timedelta
from typing import Any, TypedDict

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.cache import never_cache
from django.views import View
from django.views.generic import TemplateView

from accounts.models import User

from .authentication import signed_in_user
from .errors import ServiceError
from .forms import AddRecipeToListForm, MealPlanDayForm
from .models import MealPlanEntry, Recipe
from .services import (
    add_meal_plan_week_to_list,
    clear_meal_plan_day,
    meal_plan_slots_for_week,
    planned_meals,
    planned_recipe_count,
    recipe_search_documents,
    set_meal_plan_recipe,
    week_dates,
    week_start_for,
    _complete_meal_plan_week,
)


def _week_start_from_request(request) -> date:
    raw = request.GET.get("week") or request.POST.get("week_start")
    if raw:
        try:
            return _complete_meal_plan_week(date.fromisoformat(raw))
        except ValueError:
            pass
    return week_start_for(timezone.localdate())


@method_decorator(never_cache, name="dispatch")
class MealPlanView(LoginRequiredMixin, TemplateView):
    """Show Mon–Sun meal plan for one week.

    Never cached: meals are saved in place with HTMX, so going back to the week must load it again.
    """

    template_name = "mampio/planner/week.html"

    def get_context_data(self, **kwargs):
        """Add the planned week (from ?week=) and its forms."""
        context = super().get_context_data(**kwargs)
        context.update(_planner_context(self.request))
        return context


class MealSlot(TypedDict):
    """One meal row of a planner day: the planned entry, or the form to plan a recipe for it."""

    meal: str
    label: str
    entry: MealPlanEntry | None
    form: MealPlanDayForm | None


def _planner_context(request: HttpRequest, *, add_to_list_form: AddRecipeToListForm | None = None) -> dict[str, Any]:
    """Build the three meal rows of all seven days of the requested week, including on form errors."""
    user = signed_in_user(request)
    week_start = _week_start_from_request(request)
    slots = meal_plan_slots_for_week(user, week_start, planned_meals(user))
    recipes = list(user.recipes.order_by("title", "pk"))
    days = [
        {
            "date": day,
            "meals": [_meal_slot(user, day, meal, entry, recipes) for meal, entry in meals.items()],
        }
        for day, meals in slots.items()
    ]
    return {
        "week_start": week_start,
        "week_end": week_dates(week_start)[-1],
        "prev_week": _adjacent_week(week_start, -7),
        "next_week": _adjacent_week(week_start, 7),
        "days": days,
        "recipe_search_data": recipe_search_documents(user),
        "add_to_list_form": (
            add_to_list_form if add_to_list_form is not None
            else AddRecipeToListForm(user=user)
        ),
    }


def _meal_slot(user: User, day: date, meal: str, entry: MealPlanEntry | None, recipes: list[Recipe]) -> MealSlot:
    """Describe one meal row of a day: its entry, or the form to plan a recipe for it."""
    return {
        "meal": meal,
        "label": str(MealPlanEntry.Meal(meal).label),
        "entry": entry,
        "form": None if entry and entry.recipe else MealPlanDayForm(
            user=user,
            recipes=recipes,
            auto_id=f"plan-{day.isoformat()}-{meal}_%s",
            initial={"date": day, "meal": meal},
        ),
    }


def _meal_row(
    request: HttpRequest, week_start: date, day: date, meal: str, entry: MealPlanEntry | None
) -> HttpResponse:
    """Render one meal row on its own, for HTMX swaps."""
    user = signed_in_user(request)
    recipes = list(user.recipes.order_by("title", "pk"))
    return render(
        request,
        "mampio/planner/week.html#meal_row",
        {
            "week_start": week_start,
            "day": {"date": day},
            "slot": _meal_slot(user, day, meal, entry, recipes),
        },
    )


def _adjacent_week(week_start, offset):
    try:
        return _complete_meal_plan_week(week_start + timedelta(days=offset))
    except (OverflowError, ValueError):
        return None


class MealPlanAssignView(LoginRequiredMixin, View):
    """Assign a recipe to one meal of a day."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Plan the chosen recipe for one meal of a day, replacing that meal's recipe.

        An HTMX request gets the meal's row back (empty again on invalid input); otherwise the week reloads,
        with an error message on invalid input.
        """
        week_start = _week_start_from_request(request)
        form = MealPlanDayForm(request.POST, user=request.user)
        htmx = request.headers.get("HX-Request") == "true"
        if not form.is_valid():
            if htmx and form.cleaned_data.get("date") and form.cleaned_data.get("meal"):
                return _meal_row(request, week_start, form.cleaned_data["date"], form.cleaned_data["meal"], None)
            messages.error(request, _("Could not save the plan. Check the recipe selection."))
            return redirect(f"{reverse('mampio:planner')}?week={week_start.isoformat()}")
        day = form.cleaned_data["date"]
        meal = form.cleaned_data["meal"]
        entry = set_meal_plan_recipe(signed_in_user(request), day, form.cleaned_data["recipe"], meal)
        if htmx:
            return _meal_row(request, week_start, day, meal, entry)
        return redirect(f"{reverse('mampio:planner')}?week={week_start.isoformat()}")


class MealPlanClearView(LoginRequiredMixin, View):
    """Remove the planned recipe from one meal of a day."""

    def post(self, request: HttpRequest, day: str) -> HttpResponse:
        """Remove the planned recipe for a meal (POST `meal`, default dinner) of `day` (ISO date).

        An HTMX request gets the emptied meal row back; otherwise the week reloads. An invalid date or meal
        changes nothing and shows an error message.
        """
        week_start = _week_start_from_request(request)
        try:
            planned_day = date.fromisoformat(day)
        except ValueError:
            messages.error(request, _("Invalid date."))
            return redirect(reverse("mampio:planner"))
        meal = request.POST.get("meal", MealPlanEntry.Meal.DINNER)
        try:
            clear_meal_plan_day(signed_in_user(request), planned_day, meal)
        except ServiceError as error:
            messages.error(request, str(error))
            return redirect(reverse("mampio:planner"))
        if request.headers.get("HX-Request") == "true":
            return _meal_row(request, week_start, planned_day, meal, None)
        return redirect(f"{reverse('mampio:planner')}?week={week_start.isoformat()}")


class MealPlanAddToListView(LoginRequiredMixin, View):
    """Build a shopping list from the planned recipes in one week."""

    def post(self, request):
        """Add the ingredients of every recipe planned this week to an existing or a new list.

        Re-renders the week with status 422 when the form or the service rejects the input.
        """
        week_start = _week_start_from_request(request)
        form = AddRecipeToListForm(request.POST, user=request.user)
        if not form.is_valid():
            return render(
                request,
                "mampio/planner/week.html",
                _planner_context(request, add_to_list_form=form),
                status=422,
            )
        title = form.cleaned_data["title"]
        shopping_list = form.cleaned_data["shopping_list"]
        try:
            target = add_meal_plan_week_to_list(
                request.user,
                week_start,
                shopping_list=shopping_list,
                title=title,
            )
        except ValueError as error:
            form.add_error(None, str(error))
            return render(
                request,
                "mampio/planner/week.html",
                _planner_context(request, add_to_list_form=form),
                status=422,
            )
        recipe_count = planned_recipe_count(request.user, week_start)
        messages.success(
            request,
            ngettext(
                "Added ingredients from %(count)d planned recipe to “%(title)s”.",
                "Added ingredients from %(count)d planned recipes to “%(title)s”.",
                recipe_count,
            )
            % {"count": recipe_count, "title": target.title},
        )
        return redirect(reverse("mampio:detail", args=[target.pk]))
