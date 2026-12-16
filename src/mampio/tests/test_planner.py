"""Meal planner web views: the week, assigning and clearing meals (with and without HTMX), and building a list."""

import json
import re
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from mampio.models import MealPlanEntry, ShoppingList
from mampio.services import (
    add_meal_plan_week_to_list,
    create_item,
    create_recipe,
    set_meal_plan_recipe,
    week_start_for,
)
from mampio.tests.language import browser_language


@pytest.mark.django_db
def test_planner_week_view_lists_seven_days(client, user):
    client.force_login(user)
    week = week_start_for(date(2026, 11, 3))  # Monday

    content = client.get(reverse("mampio:planner"), {"week": week.isoformat()}).content.decode()

    assert "Meal planner" in content
    assert "Create shopping list from plan" in content
    assert "No recipe planned" not in content
    # Breakfast, lunch and dinner for each of the seven days.
    assert content.count('name="recipe"') == 21


@pytest.mark.django_db
def test_user_can_assign_clear_and_build_list_from_plan(client, user):
    client.force_login(user)
    week = week_start_for(date(2026, 11, 3))
    soup = create_recipe(
        user,
        title="Soup",
        ingredients=[{"name": "Onion", "quantity": "1"}, {"name": "Stock", "quantity": "1 l"}],
    )
    salad = create_recipe(
        user,
        title="Salad",
        ingredients=[{"name": "Onion", "quantity": "2"}, {"name": "Tomato", "quantity": "3"}],
    )
    client.force_login(user)

    monday = week
    client.post(
        reverse("mampio:planner-assign"),
        {"week_start": week.isoformat(), "date": monday.isoformat(), "meal": "dinner", "recipe": soup.pk},
    )
    client.post(
        reverse("mampio:planner-assign"),
        {
            "week_start": week.isoformat(),
            "date": (week + timedelta(days=2)).isoformat(),
            "meal": "lunch",
            "recipe": salad.pk,
        },
    )

    wednesday = week + timedelta(days=2)
    assert MealPlanEntry.objects.filter(user=user, date=monday, meal="dinner", recipe=soup).exists()
    assert MealPlanEntry.objects.filter(user=user, date=wednesday, meal="lunch", recipe=salad).exists()

    client.post(
        reverse("mampio:planner-clear", args=[monday.isoformat()]),
        {"week_start": week.isoformat(), "meal": "dinner"},
    )
    assert not MealPlanEntry.objects.filter(user=user, date=monday).exists()

    client.post(
        reverse("mampio:planner-assign"),
        {"week_start": week.isoformat(), "date": monday.isoformat(), "meal": "breakfast", "recipe": soup.pk},
    )
    response = client.post(
        reverse("mampio:planner-add-to-list"),
        {"week_start": week.isoformat(), "title": "Plan shop"},
    )
    shopping_list = ShoppingList.objects.get(user=user, title="Plan shop")
    assert response.status_code == 302
    assert response["Location"] == reverse("mampio:detail", args=[shopping_list.pk])

    onion = shopping_list.items.get(name="Onion")
    assert onion.quantity == "3"


@pytest.mark.django_db
def test_planner_entries_are_private(client, user, other_user):
    week = week_start_for(date(2026, 11, 3))
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Onion"}])
    client.force_login(user)
    client.post(
        reverse("mampio:planner-assign"),
        {"week_start": week.isoformat(), "date": week.isoformat(), "meal": "dinner", "recipe": recipe.pk},
    )
    assert MealPlanEntry.objects.filter(user=user, recipe=recipe).exists()

    client.force_login(other_user)
    assert MealPlanEntry.objects.filter(user=other_user).count() == 0
    content = client.get(reverse("mampio:planner"), {"week": week.isoformat()}).content.decode()
    assert "Soup" not in content


@pytest.mark.django_db
def test_planner_fields_have_unique_ids_and_only_offer_owned_recipes(client, user, other_user):
    from html.parser import HTMLParser

    class FormParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if "id" in attrs:
                self.ids.append(attrs["id"])

    create_recipe(user, title="My soup")
    create_recipe(other_user, title="Private soup")
    client.force_login(user)
    content = client.get(reverse("mampio:planner")).content.decode()
    parser = FormParser()
    parser.feed(content)

    assert len(parser.ids) == len(set(parser.ids))
    assert "My soup" in content
    assert "Private soup" not in content


@pytest.mark.django_db
@pytest.mark.parametrize("delete_recipe", [False, True])
def test_planner_only_shows_recipe_selection_for_empty_meals(client, user, delete_recipe):
    week = date(2026, 11, 2)
    recipe = create_recipe(user, title="Soup")
    set_meal_plan_recipe(user, week, recipe, MealPlanEntry.Meal.LUNCH)
    client.force_login(user)
    url = reverse("mampio:planner")
    selection_id = f'id="plan-{week.isoformat()}-lunch_recipe"'
    search_id = f'id="plan-{week.isoformat()}-lunch_recipe-search"'

    content = client.get(url, {"week": week.isoformat()}).content.decode()

    assert selection_id not in content
    assert search_id not in content
    assert f'id="plan-{week.isoformat()}-dinner_recipe"' in content
    assert content.count('name="recipe"') == 20
    assert f'href="{reverse("mampio:recipe-detail", args=[recipe.pk])}"' in content

    if delete_recipe:
        recipe.delete()
    else:
        client.post(
            reverse("mampio:planner-clear", args=[week.isoformat()]),
            {"week_start": week.isoformat(), "meal": "lunch"},
        )
    content = client.get(url, {"week": week.isoformat()}).content.decode()

    assert selection_id in content
    assert search_id in content
    assert content.count('name="recipe"') == 21


@pytest.mark.django_db
def test_assigning_another_recipe_replaces_the_meal_and_rejects_foreign_ids(client, user, other_user):
    day = date(2026, 11, 2)
    soup = create_recipe(user, title="Soup")
    salad = create_recipe(user, title="Salad")
    private = create_recipe(other_user, title="Private")
    client.force_login(user)
    url = reverse("mampio:planner-assign")
    data = {"date": day.isoformat(), "week_start": day.isoformat(), "meal": "lunch"}

    for recipe in (soup, salad, private):
        client.post(url, {**data, "recipe": recipe.pk})

    assert MealPlanEntry.objects.filter(user=user, date=day).count() == 1
    assert MealPlanEntry.objects.get(user=user, date=day, meal="lunch").recipe == salad
    assert not MealPlanEntry.objects.filter(user=other_user).exists()
    with pytest.raises(ValueError, match="Recipe not found"):
        set_meal_plan_recipe(user, day, private)


@pytest.mark.django_db
def test_clearing_a_day_only_changes_the_current_users_plan(client, user, other_user):
    day = date(2026, 11, 2)
    recipe = create_recipe(user, title="Soup")
    private = create_recipe(other_user, title="Salad")
    set_meal_plan_recipe(user, day, recipe)
    set_meal_plan_recipe(other_user, day, private)
    client.force_login(user)

    client.post(reverse("mampio:planner-clear", args=[day.isoformat()]), {"meal": "dinner"})

    assert not MealPlanEntry.objects.filter(user=user).exists()
    assert MealPlanEntry.objects.filter(user=other_user, date=day, recipe=private).exists()


@pytest.mark.django_db
def test_repeated_recipes_count_each_day_and_only_the_selected_week(user, other_user):
    week = date(2026, 12, 28)
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Onion", "quantity": "2"}])
    private = create_recipe(other_user, title="Private", ingredients=[{"name": "Secret"}])
    for offset in (0, 6, 7):
        set_meal_plan_recipe(user, week + timedelta(days=offset), recipe)
    set_meal_plan_recipe(other_user, week, private)
    target = ShoppingList.objects.create(user=user, title="Existing")
    create_item(target, name="onion", quantity="1", checked=True)

    result = add_meal_plan_week_to_list(user, week, shopping_list=target)

    assert result == target
    item = target.items.get()
    assert item.quantity == "5"
    assert not item.checked


@pytest.mark.django_db
def test_empty_week_does_not_create_an_empty_shopping_list(client, user):
    client.force_login(user)
    response = client.post(
        reverse("mampio:planner-add-to-list"),
        {"week_start": "2026-11-02", "title": "Empty week"},
    )

    assert response.status_code == 422
    assert "This week has no planned recipes yet." in response.content.decode()
    assert not ShoppingList.objects.filter(user=user).exists()


@pytest.mark.django_db
def test_week_to_list_rejects_other_users_shopping_lists(client, user, other_user):
    week = date(2026, 11, 2)
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Onion"}])
    set_meal_plan_recipe(user, week, recipe)
    target = ShoppingList.objects.create(user=other_user, title="Private")
    client.force_login(user)

    response = client.post(
        reverse("mampio:planner-add-to-list"),
        {"week_start": week.isoformat(), "shopping_list": target.pk},
    )

    assert response.status_code == 422
    assert not target.items.exists()
    with pytest.raises(ValueError, match="Invalid shopping list"):
        add_meal_plan_week_to_list(user, week, shopping_list=target)


@pytest.mark.django_db
def test_building_a_weekly_list_is_atomic(user):
    week = date(2026, 11, 2)
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Onion"}, {"name": "Stock"}])
    set_meal_plan_recipe(user, week, recipe)
    from mampio import services

    original_create_item = services.create_item

    def fail_on_second_item(shopping_list, **kwargs):
        if kwargs["name"] == "Stock":
            raise IntegrityError("Ingredient could not be added")
        return original_create_item(shopping_list, **kwargs)

    with patch.object(services, "create_item", side_effect=fail_on_second_item):
        with pytest.raises(IntegrityError):
            add_meal_plan_week_to_list(user, week, shopping_list=None, title="Weekly shop")

    assert not ShoppingList.objects.filter(user=user).exists()
    assert not user.articles.exists()


@pytest.mark.django_db
def test_week_navigation_normalizes_to_monday_and_preserves_year_boundary(client, user):
    client.force_login(user)
    response = client.get(reverse("mampio:planner"), {"week": "2027-01-01"})

    assert response.context["week_start"] == date(2026, 12, 28)
    assert response.context["week_end"] == date(2027, 1, 3)
    assert response.context["prev_week"] == date(2026, 12, 21)
    assert response.context["next_week"] == date(2027, 1, 4)


@pytest.mark.django_db
@pytest.mark.parametrize("action", ["planner", "planner-assign", "planner-clear", "planner-add-to-list"])
def test_planner_requires_login(client, action):
    url = reverse(f"mampio:{action}", args=["2026-11-02"] if action == "planner-clear" else [])
    response = client.get(url) if action == "planner" else client.post(url)

    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))


@pytest.mark.django_db
def test_planner_uses_german_translations(client, user):
    client.force_login(user)
    with browser_language(client, "de"):
        content = client.get(reverse("mampio:planner")).content.decode()

    assert "Wochenplaner" in content
    assert "Rezept suchen" in content
    assert "Kein Rezept geplant" not in content
    assert "Suche in Rezepttiteln." not in content
    assert "Einkaufsliste aus Plan erstellen" in content


@pytest.mark.django_db
@pytest.mark.parametrize("uploaded_picture", [False, True])
def test_planner_search_data_includes_owned_titles_descriptions_ingredients_and_pictures(
    client, user, other_user, uploaded_picture
):
    recipe = create_recipe(
        user,
        title='Soup </script><script>alert("recipe")</script>',
        description="Fresh vegetables",
        image_url="https://example.com/soup.jpg",
        ingredients=[{"name": "Onion", "quantity": "200 g"}],
        steps=[{"text": "Simmer slowly."}],
    )
    if uploaded_picture:
        recipe.image = "recipes/uploaded-soup.png"
        recipe.save(update_fields=["image"])
    create_recipe(
        other_user,
        title="Private recipe",
        description="Private description",
        image_url="https://example.com/private-recipe.jpg",
        ingredients=[{"name": "Private ingredient"}],
        steps=[{"text": "Private instructions"}],
    )
    client.force_login(user)

    content = client.get(reverse("mampio:planner")).content.decode()

    data = re.search(
        r'<script id="recipe-search-data" type="application/json">(.*?)</script>', content, re.S
    )
    assert data is not None
    assert "</script>" not in data.group(1)
    documents = json.loads(data.group(1))
    assert set(documents) == {str(recipe.pk)}
    document = documents[str(recipe.pk)]
    # The image URL could not be downloaded (no network in tests), so only an upload is shown.
    assert document["picture_url"] == ("/media/recipes/uploaded-soup.png" if uploaded_picture else "")
    assert "https://example.com/soup.jpg" not in content
    assert document["text"] == recipe.title
    # The picker matches the same fields as the recipe list search, but not quantities or steps.
    assert document["description"] == "Fresh vegetables"
    assert document["ingredients"] == ["Onion"]
    for term in ("200 g", "Simmer slowly."):
        assert term not in data.group(1)
    for term in ("Private recipe", "Private description", "Private ingredient", "Private instructions"):
        assert term not in content
    assert "https://example.com/private-recipe.jpg" not in content


@pytest.mark.django_db
def test_assigning_a_recipe_does_not_show_a_status_message(client, user):
    week = date(2026, 11, 2)
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    response = client.post(
        reverse("mampio:planner-assign"),
        {"week_start": week.isoformat(), "date": week.isoformat(), "meal": "dinner", "recipe": recipe.pk},
        follow=True,
    )
    assert response.status_code == 200
    assert MealPlanEntry.objects.filter(user=user, date=week, recipe=recipe).exists()
    assert not list(response.context["messages"])


@pytest.mark.django_db
def test_clearing_a_planned_recipe_does_not_show_a_status_message(client, user):
    week = date(2026, 11, 2)
    recipe = create_recipe(user, title="Soup")
    set_meal_plan_recipe(user, week, recipe)
    client.force_login(user)
    response = client.post(
        reverse("mampio:planner-clear", args=[week.isoformat()]),
        {"week_start": week.isoformat(), "meal": "dinner"},
        follow=True,
    )
    assert response.status_code == 200
    assert not MealPlanEntry.objects.filter(user=user, date=week).exists()
    assert not list(response.context["messages"])


@pytest.mark.django_db
def test_planner_week_loads_the_recipe_catalog_once_for_all_day_forms(client, user):
    client.force_login(user)
    week = week_start_for(date(2026, 11, 3))

    def recipe_queries(count):
        user.recipes.all().delete()
        recipes = [
            create_recipe(user, title=f"Recipe {index}", ingredients=[{"name": "Salt"}, {"name": "Pepper"}])
            for index in range(count)
        ]
        with CaptureQueriesContext(connection) as queries:
            content = client.get(reverse("mampio:planner"), {"week": week.isoformat()}).content.decode()
        assert content.count(f'<option value="{recipes[-1].pk}">') == 21
        assert content.count('"Pepper"') == count
        return [
            query["sql"]
            for query in queries
            if 'FROM "shopping_recipe"' in query["sql"] or 'FROM "shopping_recipeingredient"' in query["sql"]
        ]

    one, five = recipe_queries(1), recipe_queries(5)
    assert len(one) == len(five)
    # One query for the 21 meal selects, one for the autocomplete data and one for its ingredients.
    assert len(five) == 3


@pytest.mark.django_db
def test_planner_rejects_assigning_another_users_recipe(client, user, other_user):
    client.force_login(user)
    day = date(2026, 11, 3)
    private = create_recipe(other_user, title="Private")

    response = client.post(reverse("mampio:planner-assign"), {"date": day.isoformat(), "recipe": private.pk,
                                                               "meal": "dinner",
                                                               "week_start": week_start_for(day).isoformat()})

    assert response.status_code == 302
    assert not MealPlanEntry.objects.filter(user=user).exists()


def _hx_post(client, url: str, data: dict):
    return client.post(url, data, HTTP_HX_REQUEST="true")


@pytest.mark.django_db
def test_htmx_assign_saves_the_meal_and_returns_only_its_row(client, user):
    day = date(2026, 11, 3)
    soup = create_recipe(user, title="Soup")
    client.force_login(user)

    response = _hx_post(
        client,
        reverse("mampio:planner-assign"),
        {"week_start": "2026-11-02", "date": day.isoformat(), "meal": "breakfast", "recipe": soup.pk},
    )

    assert response.status_code == 200
    content = response.content.decode()
    assert "<html" not in content
    assert f'id="meal-{day.isoformat()}-breakfast"' in content
    assert "Soup" in content
    assert reverse("mampio:planner-clear", args=[day.isoformat()]) in content
    assert 'name="meal" value="breakfast"' in content
    assert 'name="recipe"' not in content
    assert MealPlanEntry.objects.get(user=user, date=day).meal == "breakfast"


@pytest.mark.django_db
def test_htmx_clear_removes_only_that_meal_and_returns_an_empty_row(client, user):
    day = date(2026, 11, 3)
    soup = create_recipe(user, title="Soup")
    set_meal_plan_recipe(user, day, soup, MealPlanEntry.Meal.LUNCH)
    set_meal_plan_recipe(user, day, soup, MealPlanEntry.Meal.DINNER)
    client.force_login(user)

    response = _hx_post(
        client, reverse("mampio:planner-clear", args=[day.isoformat()]), {"week_start": "2026-11-02", "meal": "lunch"}
    )

    assert response.status_code == 200
    content = response.content.decode()
    assert "<html" not in content
    assert f'id="meal-{day.isoformat()}-lunch"' in content
    assert reverse("mampio:recipe-detail", args=[soup.pk]) not in content
    assert f'id="plan-{day.isoformat()}-lunch_recipe"' in content
    assert list(MealPlanEntry.objects.filter(user=user).values_list("meal", flat=True)) == ["dinner"]


@pytest.mark.django_db
def test_without_htmx_assign_and_clear_go_back_to_the_week(client, user):
    day = date(2026, 11, 3)
    soup = create_recipe(user, title="Soup")
    client.force_login(user)
    week_url = f"{reverse('mampio:planner')}?week=2026-11-02"

    assigned = client.post(
        reverse("mampio:planner-assign"),
        {"week_start": "2026-11-02", "date": day.isoformat(), "meal": "lunch", "recipe": soup.pk},
    )
    assert assigned.status_code == 302
    assert assigned["Location"] == week_url
    assert MealPlanEntry.objects.filter(user=user, date=day, meal="lunch").exists()

    cleared = client.post(
        reverse("mampio:planner-clear", args=[day.isoformat()]), {"week_start": "2026-11-02", "meal": "lunch"}
    )
    assert cleared.status_code == 302
    assert cleared["Location"] == week_url
    assert not MealPlanEntry.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize("htmx", [False, True])
def test_assigning_an_unknown_meal_changes_nothing(client, user, htmx):
    soup = create_recipe(user, title="Soup")
    client.force_login(user)
    headers = {"HTTP_HX_REQUEST": "true"} if htmx else {}

    response = client.post(
        reverse("mampio:planner-assign"),
        {"week_start": "2026-11-02", "date": "2026-11-03", "meal": "brunch", "recipe": soup.pk},
        follow=True,
        **headers,
    )

    assert "Could not save the plan. Check the recipe selection." in response.content.decode()
    assert not MealPlanEntry.objects.exists()


@pytest.mark.django_db
def test_htmx_assigning_another_users_recipe_keeps_the_meal_empty(client, user, other_user):
    private = create_recipe(other_user, title="Private")
    client.force_login(user)

    response = _hx_post(
        client,
        reverse("mampio:planner-assign"),
        {"week_start": "2026-11-02", "date": "2026-11-03", "meal": "dinner", "recipe": private.pk},
    )

    assert response.status_code == 200
    content = response.content.decode()
    assert 'id="meal-2026-11-03-dinner"' in content
    assert "Private" not in content
    assert not MealPlanEntry.objects.exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("day", "meal", "message"),
    [("2026-11-03", "brunch", "Invalid meal."), ("2026-02-30", "dinner", "Invalid date.")],
)
def test_clearing_with_an_unknown_meal_or_a_bad_date_changes_nothing(client, user, day, meal, message):
    soup = create_recipe(user, title="Soup")
    set_meal_plan_recipe(user, date(2026, 11, 3), soup)
    client.force_login(user)

    response = client.post(reverse("mampio:planner-clear", args=[day]), {"meal": meal}, follow=True)

    assert message in [str(item) for item in response.context["messages"]]
    assert MealPlanEntry.objects.filter(user=user).count() == 1
