"""Breakfast, lunch and dinner per day: the model constraint, the migration of existing plans, and the services."""

from datetime import date

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor

from mampio.models import MealPlanEntry
from mampio.services import (
    ServiceError,
    add_meal_plan_week_to_list,
    clear_meal_plan_day,
    create_recipe,
    set_meal_plan_recipe,
)

BEFORE_MEALS = [("shopping", "0003_recipe_fiber")]
WITH_MEALS = [("shopping", "0004_mealplanentry_meal")]


@pytest.mark.django_db
def test_a_day_holds_one_recipe_per_meal_and_user(user, other_user):
    day = date(2027, 1, 4)
    soup = create_recipe(user, title="Soup")
    porridge = create_recipe(user, title="Porridge")
    private = create_recipe(other_user, title="Private")

    MealPlanEntry.objects.create(user=user, date=day, meal=MealPlanEntry.Meal.BREAKFAST, recipe=porridge)
    MealPlanEntry.objects.create(user=user, date=day, meal=MealPlanEntry.Meal.DINNER, recipe=soup)
    MealPlanEntry.objects.create(user=other_user, date=day, meal=MealPlanEntry.Meal.DINNER, recipe=private)
    with pytest.raises(IntegrityError), transaction.atomic():
        MealPlanEntry.objects.create(user=user, date=day, meal=MealPlanEntry.Meal.DINNER, recipe=porridge)

    assert MealPlanEntry.objects.filter(user=user, date=day).count() == 2


@pytest.mark.django_db(transaction=True)
def test_migration_turns_existing_plan_entries_into_dinner():
    executor = MigrationExecutor(connection)
    executor.migrate(BEFORE_MEALS)
    old_apps = executor.loader.project_state(BEFORE_MEALS).apps
    user = old_apps.get_model("accounts", "User").objects.create(email="cook@example.com")
    recipe = old_apps.get_model("shopping", "Recipe").objects.create(user=user, title="Soup")
    entry = old_apps.get_model("shopping", "MealPlanEntry").objects.create(
        user=user, date=date(2027, 1, 4), recipe=recipe
    )

    executor = MigrationExecutor(connection)
    executor.migrate(WITH_MEALS)
    new_apps = executor.loader.project_state(WITH_MEALS).apps
    entries = new_apps.get_model("shopping", "MealPlanEntry").objects

    assert entries.get(pk=entry.pk).meal == "dinner"
    entries.create(user_id=user.pk, date=date(2027, 1, 4), meal="breakfast", recipe_id=recipe.pk)
    with pytest.raises(IntegrityError), transaction.atomic():
        entries.create(user_id=user.pk, date=date(2027, 1, 4), meal="dinner", recipe_id=recipe.pk)
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db
def test_setting_and_clearing_a_meal_leaves_the_other_meals_alone(user):
    day = date(2027, 1, 4)
    porridge = create_recipe(user, title="Porridge")
    salad = create_recipe(user, title="Salad")
    soup = create_recipe(user, title="Soup")
    set_meal_plan_recipe(user, day, porridge, MealPlanEntry.Meal.BREAKFAST)
    set_meal_plan_recipe(user, day, salad, MealPlanEntry.Meal.LUNCH)
    set_meal_plan_recipe(user, day, soup)

    set_meal_plan_recipe(user, day, soup, MealPlanEntry.Meal.LUNCH)
    clear_meal_plan_day(user, day, MealPlanEntry.Meal.BREAKFAST)

    assert {entry.meal: entry.recipe for entry in MealPlanEntry.objects.filter(user=user)} == {
        "lunch": soup,
        "dinner": soup,
    }
    clear_meal_plan_day(user, day)
    assert list(MealPlanEntry.objects.filter(user=user).values_list("meal", flat=True)) == ["lunch"]


@pytest.mark.django_db
def test_an_unknown_meal_is_rejected(user):
    soup = create_recipe(user, title="Soup")

    with pytest.raises(ServiceError, match="Invalid meal"):
        set_meal_plan_recipe(user, date(2027, 1, 4), soup, "brunch")
    with pytest.raises(ServiceError, match="Invalid meal"):
        clear_meal_plan_day(user, date(2027, 1, 4), "brunch")

    assert not MealPlanEntry.objects.exists()


@pytest.mark.django_db
def test_shopping_list_from_the_week_takes_every_meal(user):
    monday = date(2027, 1, 4)
    porridge = create_recipe(user, title="Porridge", ingredients=[{"name": "Oats", "quantity": "100 g"}])
    salad = create_recipe(user, title="Salad", ingredients=[{"name": "Tomato", "quantity": "2"}])
    soup = create_recipe(user, title="Soup", ingredients=[{"name": "Tomato", "quantity": "3"}])
    set_meal_plan_recipe(user, monday, porridge, MealPlanEntry.Meal.BREAKFAST)
    set_meal_plan_recipe(user, monday, salad, MealPlanEntry.Meal.LUNCH)
    set_meal_plan_recipe(user, monday, soup, MealPlanEntry.Meal.DINNER)

    shopping_list = add_meal_plan_week_to_list(user, monday, shopping_list=None, title="Week")

    assert {item.name: item.quantity for item in shopping_list.items.all()} == {"Oats": "100 g", "Tomato": "5"}
