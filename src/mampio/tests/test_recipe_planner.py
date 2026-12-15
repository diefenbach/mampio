"""Planning a recipe from its detail page."""

from datetime import date

import pytest
from django.urls import reverse

from mampio.models import MealPlanEntry
from mampio.services import create_recipe, set_meal_plan_recipe
from mampio.tests.language import browser_language


@pytest.mark.django_db
def test_recipe_can_be_planned_from_its_detail_page(client, user):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    response = client.post(
        reverse("mampio:recipe-add-to-planner", args=[recipe.pk]),
        {"date": "2027-01-06", "meal": "dinner"},
        follow=True,
    )
    assert response.status_code == 200
    assert response.redirect_chain == [(reverse("mampio:planner") + "?week=2027-01-04", 302)]
    assert MealPlanEntry.objects.get(user=user, date=date(2027, 1, 6)).recipe == recipe
    assert not list(response.context["messages"])


@pytest.mark.django_db
@pytest.mark.parametrize("day", ["", "not-a-date", "2027-02-30"])
def test_invalid_date_keeps_recipe_page_and_reopens_the_modal(client, user, day):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    response = client.post(
        reverse("mampio:recipe-add-to-planner", args=[recipe.pk]), {"date": day}
    )
    assert response.status_code == 422
    assert response.context["recipe"] == recipe
    assert response.context["add_to_planner_form"].errors["date"]
    assert 'data-open-on-error="true"' in response.content.decode()
    assert not MealPlanEntry.objects.exists()


@pytest.mark.django_db
def test_recipe_planning_is_private_and_replaces_only_the_users_day(client, user, other_user):
    day = date(2027, 1, 6)
    original = create_recipe(user, title="Soup")
    replacement = create_recipe(user, title="Salad")
    private = create_recipe(other_user, title="Private")
    set_meal_plan_recipe(user, day, original)
    set_meal_plan_recipe(other_user, day, private)
    client.force_login(user)

    response = client.post(
        reverse("mampio:recipe-add-to-planner", args=[replacement.pk]), {"date": str(day), "meal": "dinner"}
    )
    assert response.status_code == 302
    assert MealPlanEntry.objects.get(user=user, date=day).recipe == replacement
    assert MealPlanEntry.objects.get(user=other_user, date=day).recipe == private
    assert client.post(
        reverse("mampio:recipe-add-to-planner", args=[private.pk]), {"date": "2027-01-07", "meal": "dinner"}
    ).status_code == 404
    assert MealPlanEntry.objects.count() == 2


@pytest.mark.django_db
def test_recipe_planning_requires_login_and_post(client, user):
    recipe = create_recipe(user, title="Soup")
    url = reverse("mampio:recipe-add-to-planner", args=[recipe.pk])
    assert client.post(url, {"date": "2027-01-06"}).status_code == 302
    client.force_login(user)
    assert client.get(url).status_code == 405
    assert not MealPlanEntry.objects.exists()


@pytest.mark.django_db
def test_recipe_planning_modal_uses_a_native_datepicker_and_german_labels(client, user):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    with browser_language(client, "de"):
        response = client.get(reverse("mampio:recipe-detail", args=[recipe.pk]))
    content = response.content.decode()
    assert 'type="date"' in content
    assert "Rezept planen" in content
    assert "Auf Einkaufsliste setzen" in content
    assert "Auf eine Einkaufsliste setzen" not in content
    assert "Zum Wochenplaner hinzufügen" in content
    assert "Datum" in content
    assert response.context["add_to_planner_form"].fields["date"].required


@pytest.mark.django_db
def test_recipe_overview_has_owned_actions_and_only_one_modal_per_action(client, user, other_user):
    recipe = create_recipe(user, title="Soup")
    private = create_recipe(other_user, title="Private recipe")
    other_user.shopping_lists.create(title="Private shopping list")
    client.force_login(user)
    content = client.get(reverse("mampio:recipes")).content.decode()
    for action in ("recipe-add-to-planner", "recipe-add-to-list"):
        assert reverse(f"mampio:{action}", args=[recipe.pk]) in content
        assert reverse(f"mampio:{action}", args=[private.pk]) not in content
    assert content.count('id="add-to-list-modal"') == 1
    assert content.count('id="add-to-planner-modal"') == 1
    assert "Private recipe" not in content
    assert "Private shopping list" not in content


@pytest.mark.django_db
def test_recipe_is_planned_for_the_chosen_meal_and_keeps_the_others(client, user):
    porridge = create_recipe(user, title="Porridge")
    soup = create_recipe(user, title="Soup")
    set_meal_plan_recipe(user, date(2027, 1, 6), soup)
    client.force_login(user)

    response = client.post(
        reverse("mampio:recipe-add-to-planner", args=[porridge.pk]), {"date": "2027-01-06", "meal": "breakfast"}
    )

    assert response.status_code == 302
    assert {entry.meal: entry.recipe for entry in MealPlanEntry.objects.filter(user=user)} == {
        "breakfast": porridge,
        "dinner": soup,
    }


@pytest.mark.django_db
def test_recipe_planning_offers_the_meals_with_dinner_preselected(client, user):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    with browser_language(client, "de"):
        content = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()

    meal_select = content.split('name="meal"')[1].split("</select>")[0]
    assert '<option value="breakfast">Frühstück</option>' in meal_select
    assert '<option value="lunch">Mittagessen</option>' in meal_select
    assert '<option value="dinner" selected>Abendessen</option>' in meal_select
    assert "Mahlzeit" in content


@pytest.mark.django_db
def test_recipe_planning_rejects_an_unknown_meal(client, user):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)

    response = client.post(
        reverse("mampio:recipe-add-to-planner", args=[recipe.pk]), {"date": "2027-01-06", "meal": "brunch"}
    )

    assert response.status_code == 422
    assert response.context["add_to_planner_form"].errors["meal"]
    assert not MealPlanEntry.objects.exists()
