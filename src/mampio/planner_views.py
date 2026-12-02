"""Views of the weekly meal planner."""

from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views import View
from django.views.generic import TemplateView

from .forms import AddRecipeToListForm, MealPlanDayForm
from .services import (
    add_meal_plan_week_to_list,
    clear_meal_plan_day,
    meal_plan_for_week,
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


class MealPlanView(LoginRequiredMixin, TemplateView):
    """Show Mon–Sun meal plan for one week."""

    template_name = "mampio/planner/week.html"

    def get_context_data(self, **kwargs):
        """Add the planned week (from ?week=) and its forms."""
        context = super().get_context_data(**kwargs)
        context.update(_planner_context(self.request))
        return context


def _planner_context(request, *, add_to_list_form=None):
    """Build all seven day forms for the requested week, including on form errors."""
    week_start = _week_start_from_request(request)
    plan = meal_plan_for_week(request.user, week_start)
    recipes = list(request.user.recipes.order_by("title", "pk"))
    days = []
    for day in week_dates(week_start):
        entry = plan.get(day)
        days.append(
            {
                "date": day,
                "entry": entry,
                "form": MealPlanDayForm(
                    user=request.user,
                    recipes=recipes,
                    auto_id=f"plan-{day.isoformat()}_%s",
                    initial={
                        "date": day,
                        "recipe": entry.recipe_id if entry else None,
                    },
                ),
            }
        )
    return {
        "week_start": week_start,
        "week_end": week_dates(week_start)[-1],
        "prev_week": _adjacent_week(week_start, -7),
        "next_week": _adjacent_week(week_start, 7),
        "days": days,
        "recipe_search_data": recipe_search_documents(request.user),
        "add_to_list_form": (
            add_to_list_form if add_to_list_form is not None
            else AddRecipeToListForm(user=request.user)
        ),
    }


def _adjacent_week(week_start, offset):
    try:
        return _complete_meal_plan_week(week_start + timedelta(days=offset))
    except (OverflowError, ValueError):
        return None


class MealPlanAssignView(LoginRequiredMixin, View):
    """Assign a recipe to one day."""

    def post(self, request):
        """Plan the chosen recipe for one day, replacing that day's recipe, and return to the week.
        """
        week_start = _week_start_from_request(request)
        form = MealPlanDayForm(request.POST, user=request.user)
        if not form.is_valid():
            messages.error(request, _("Could not save the plan. Check the recipe selection."))
            return redirect(f"{reverse('mampio:planner')}?week={week_start.isoformat()}")
        day = form.cleaned_data["date"]
        set_meal_plan_recipe(request.user, day, form.cleaned_data["recipe"])
        return redirect(f"{reverse('mampio:planner')}?week={week_start.isoformat()}")


class MealPlanClearView(LoginRequiredMixin, View):
    """Remove the planned recipe from one day."""

    def post(self, request, day):
        """Remove the planned recipe for `day` (ISO date) and return to the week."""
        week_start = _week_start_from_request(request)
        try:
            planned_day = date.fromisoformat(day)
        except ValueError:
            messages.error(request, _("Invalid date."))
            return redirect(reverse("mampio:planner"))
        clear_meal_plan_day(request.user, planned_day)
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
