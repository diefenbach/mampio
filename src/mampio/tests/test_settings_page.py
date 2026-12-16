"""The settings page: choosing the planned meals (with and without HTMX), its cards and the slimmed user menu."""

from datetime import date

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from mampio.models import MealPlanEntry, ShoppingList
from mampio.services import create_recipe, week_start_for
from mampio.tests.language import browser_language

SETTINGS = reverse("mampio:settings")
HTMX = {"HTTP_HX_REQUEST": "true"}
ALL_MEALS = ["breakfast", "lunch", "dinner"]
BEFORE_PLANNED_MEALS = [("accounts", "0001_initial")]
WITH_PLANNED_MEALS = [("accounts", "0002_user_planned_meals")]


def _checked(content: str) -> list[str]:
    """Return the values of the checked meal boxes in the order they are shown."""
    checked = []
    for chunk in content.split('name="meals"')[1:]:
        tag = chunk.split(">", 1)[0]
        if "checked" in tag:
            checked.append(tag.split('value="', 1)[1].split('"', 1)[0])
    return checked


def _section(content: str, title_id: str) -> str:
    return content.split(f'aria-labelledby="{title_id}"', 1)[1].split("</section>", 1)[0]


def _account_menu(content: str) -> str:
    return content.split('<ul class="dropdown-menu', 1)[1].split("</ul>", 1)[0]


@pytest.mark.django_db
def test_settings_page_requires_sign_in(client):
    response = client.get(SETTINGS)

    assert response.status_code == 302
    assert response["Location"].startswith(reverse("account_login"))


@pytest.mark.django_db
def test_a_new_user_plans_all_three_meals(client, user):
    client.force_login(user)

    content = client.get(SETTINGS).content.decode()

    # The database default spells the meals out; it must stay in step with the model's choices.
    assert user.planned_meals == MealPlanEntry.Meal.values == ALL_MEALS
    assert _checked(content) == ALL_MEALS


@pytest.mark.django_db
def test_htmx_saves_the_meal_choice_and_returns_only_the_meals_card(client, user, other_user):
    client.force_login(user)

    response = client.post(SETTINGS, {"meals": ["dinner", "breakfast"]}, **HTMX)

    content = response.content.decode()
    assert response.status_code == 200
    assert "<html" not in content
    assert 'id="settings-meals"' in content
    assert "Saved" in content
    assert _checked(content) == ["breakfast", "dinner"]
    user.refresh_from_db()
    other_user.refresh_from_db()
    assert user.planned_meals == ["breakfast", "dinner"]
    assert other_user.planned_meals == ALL_MEALS


@pytest.mark.django_db
def test_without_javascript_the_choice_is_saved_and_the_whole_page_shown(client, user):
    client.force_login(user)

    response = client.post(SETTINGS, {"meals": ["lunch"]})

    content = response.content.decode()
    assert response.status_code == 200
    assert "<html" in content
    assert "Saved" in content
    assert _checked(content) == ["lunch"]
    user.refresh_from_db()
    assert user.planned_meals == ["lunch"]


@pytest.mark.django_db
@pytest.mark.parametrize("data", [{}, {"meals": ["snack"]}, {"meals": ["dinner", "snack"]}])
def test_no_meal_or_an_unknown_meal_is_rejected_and_keeps_the_stored_choice(client, user, data):
    user.planned_meals = ["lunch", "dinner"]
    user.save()
    client.force_login(user)

    page = client.post(SETTINGS, data)
    card = client.post(SETTINGS, data, **HTMX)

    assert page.status_code == 422
    # HTMX swaps only successful responses by default, so the card with its error comes back as 200.
    assert card.status_code == 200
    for response in (page, card):
        content = response.content.decode()
        assert "Saved" not in content
        assert "text-danger" in content
        assert _checked(content) == ["lunch", "dinner"]
    user.refresh_from_db()
    assert user.planned_meals == ["lunch", "dinner"]


@pytest.mark.django_db
def test_an_empty_choice_names_the_rule_in_german(client, user):
    client.force_login(user)

    with browser_language(client, "de"):
        content = client.post(SETTINGS, {}, **HTMX).content.decode()

    assert "Wähle mindestens eine Mahlzeit." in content
    assert "Mahlzeiten" in content


@pytest.mark.django_db
def test_settings_page_links_the_shopping_data_and_account_pages(client, user):
    client.force_login(user)

    content = client.get(SETTINGS).content.decode()

    for name in ("articles", "departments", "import-json", "export-json", "account-delete"):
        assert f'href="{reverse(f"mampio:{name}")}"' in content
    assert f'action="{reverse("account_logout")}"' in content
    assert f'action="{reverse("set_language")}"' in content
    assert f'name="next" value="{SETTINGS}"' in content
    assert user.email in content


@pytest.mark.django_db
def test_settings_keeps_the_list_to_return_to_for_articles_and_departments(client, user, other_user):
    own = ShoppingList.objects.create(user=user, title="Market")
    foreign = ShoppingList.objects.create(user=other_user, title="Private")
    client.force_login(user)

    detail = client.get(reverse("mampio:detail", args=[own.pk])).content.decode()
    assert f'href="{SETTINGS}?list={own.pk}"' in _account_menu(detail)

    content = client.get(SETTINGS, {"list": own.pk}).content.decode()
    assert f'href="{reverse("mampio:articles")}?list={own.pk}"' in content
    assert f'href="{reverse("mampio:departments")}?list={own.pk}"' in content

    foreign_content = client.get(SETTINGS, {"list": foreign.pk}).content.decode()
    assert f'href="{reverse("mampio:articles")}"' in foreign_content
    assert f'href="{reverse("mampio:departments")}"' in foreign_content


@pytest.mark.django_db
def test_user_menu_offers_only_settings_help_and_log_out(client, user):
    client.force_login(user)

    menu = _account_menu(client.get(reverse("mampio:recipes")).content.decode())

    assert f'href="{SETTINGS}"' in menu
    assert ">Settings</span>" in menu
    assert f'href="{reverse("mampio:help")}"' in menu
    assert f'action="{reverse("account_logout")}"' in menu
    for name in ("articles", "departments", "import-json", "export-json", "account-delete"):
        assert reverse(f"mampio:{name}") not in menu
    assert 'name="language"' not in menu


@pytest.mark.django_db
def test_planner_shows_only_the_chosen_meals_and_keeps_the_other_entries(client, user):
    monday = week_start_for(date(2027, 1, 4))
    porridge = create_recipe(user, title="Porridge")
    soup = create_recipe(user, title="Soup")
    MealPlanEntry.objects.create(user=user, date=monday, meal="breakfast", recipe=porridge)
    MealPlanEntry.objects.create(user=user, date=monday, meal="dinner", recipe=soup)
    client.force_login(user)
    client.post(SETTINGS, {"meals": ["dinner"]})

    content = client.get(reverse("mampio:planner"), {"week": monday.isoformat()}).content.decode()

    assert content.count('class="planner-meal planner-meal-dinner') == 7
    assert "planner-meal-breakfast" not in content
    assert "planner-meal-lunch" not in content
    assert reverse("mampio:recipe-detail", args=[porridge.pk]) not in content
    assert reverse("mampio:recipe-detail", args=[soup.pk]) in content
    assert MealPlanEntry.objects.filter(user=user, meal="breakfast", recipe=porridge).exists()

    client.post(SETTINGS, {"meals": ALL_MEALS})
    again = client.get(reverse("mampio:planner"), {"week": monday.isoformat()}).content.decode()
    assert reverse("mampio:recipe-detail", args=[porridge.pk]) in again


@pytest.mark.django_db
def test_week_shopping_list_leaves_out_meals_that_are_not_planned(client, user):
    monday = week_start_for(date(2027, 1, 4))
    porridge = create_recipe(user, title="Porridge", ingredients=[{"name": "Oats"}])
    soup = create_recipe(user, title="Soup", ingredients=[{"name": "Onion"}])
    MealPlanEntry.objects.create(user=user, date=monday, meal="breakfast", recipe=porridge)
    MealPlanEntry.objects.create(user=user, date=monday, meal="dinner", recipe=soup)
    client.force_login(user)
    client.post(SETTINGS, {"meals": ["lunch", "dinner"]})

    response = client.post(
        reverse("mampio:planner-add-to-list"), {"week_start": monday.isoformat(), "title": "Week shop"}, follow=True
    )

    shopping_list = ShoppingList.objects.get(user=user, title="Week shop")
    assert list(shopping_list.items.values_list("name", flat=True)) == ["Onion"]
    assert "Added ingredients from 1 planned recipe" in response.content.decode()


@pytest.mark.django_db
def test_week_with_only_unplanned_meals_cannot_be_copied(client, user):
    monday = week_start_for(date(2027, 1, 4))
    porridge = create_recipe(user, title="Porridge", ingredients=[{"name": "Oats"}])
    MealPlanEntry.objects.create(user=user, date=monday, meal="breakfast", recipe=porridge)
    client.force_login(user)
    client.post(SETTINGS, {"meals": ["dinner"]})

    response = client.post(
        reverse("mampio:planner-add-to-list"), {"week_start": monday.isoformat(), "title": "Week shop"}
    )

    assert response.status_code == 422
    assert "This week has no planned recipes yet." in response.content.decode()
    assert not ShoppingList.objects.filter(user=user, title="Week shop").exists()


@pytest.mark.django_db
def test_other_users_keep_their_meals(client, user, other_user):
    monday = week_start_for(date(2027, 1, 4))
    client.force_login(user)
    client.post(SETTINGS, {"meals": ["dinner"]})
    client.force_login(other_user)

    content = client.get(reverse("mampio:planner"), {"week": monday.isoformat()}).content.decode()

    for meal in ALL_MEALS:
        assert content.count(f'class="planner-meal planner-meal-{meal}') == 7


@pytest.mark.django_db
def test_api_week_still_lists_all_meals_when_dinner_is_not_planned(client, user):
    """The settings shape the planner pages; the API and MCP keep reading every stored meal."""
    monday = week_start_for(date(2027, 1, 4))
    soup = create_recipe(user, title="Soup")
    MealPlanEntry.objects.create(user=user, date=monday, meal="dinner", recipe=soup)
    client.force_login(user)
    client.post(SETTINGS, {"meals": ["breakfast"]})
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")

    response = api.get(reverse("meal-plan-list"), {"week": monday.isoformat()})

    assert response.status_code == 200
    first_day = response.json()["days"][0]
    assert set(first_day["meals"]) == set(ALL_MEALS)
    assert first_day["recipe"] == {"id": soup.pk, "title": "Soup"}


@pytest.mark.django_db(transaction=True)
def test_migration_gives_existing_users_all_three_meals():
    executor = MigrationExecutor(connection)
    executor.migrate(BEFORE_PLANNED_MEALS)
    old_apps = executor.loader.project_state(BEFORE_PLANNED_MEALS).apps
    user = old_apps.get_model("accounts", "User").objects.create(email="cook@example.com")

    executor = MigrationExecutor(connection)
    executor.migrate(WITH_PLANNED_MEALS)
    new_apps = executor.loader.project_state(WITH_PLANNED_MEALS).apps

    assert new_apps.get_model("accounts", "User").objects.get(pk=user.pk).planned_meals == ALL_MEALS
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.mark.django_db
def test_home_shows_only_the_chosen_meals_of_today_and_the_week(client, user, mocker):
    today = date(2027, 1, 1)
    mocker.patch("mampio.views.timezone.localdate", return_value=today)
    porridge = create_recipe(user, title="Porridge")
    soup = create_recipe(user, title="Soup")
    MealPlanEntry.objects.create(user=user, date=today, meal="breakfast", recipe=porridge)
    MealPlanEntry.objects.create(user=user, date=today, meal="dinner", recipe=soup)
    client.force_login(user)
    client.post(SETTINGS, {"meals": ["lunch", "dinner"]})

    content = client.get(reverse("mampio:home")).content.decode()

    today_section = _section(content, "home-today-title")
    week_strip = _section(content, "home-week-title")
    assert "Porridge" not in today_section
    assert "Soup" in today_section
    assert f"#meal-{today.isoformat()}-lunch" in today_section
    assert "Breakfast" not in today_section
    assert week_strip.count("home-week-thumbs") == 1
    assert 'title="Dinner: Soup"' in week_strip
    assert "Porridge" not in week_strip


@pytest.mark.django_db
def test_api_copy_of_the_week_leaves_out_meals_that_are_not_planned(client, user):
    monday = week_start_for(date(2027, 1, 4))
    porridge = create_recipe(user, title="Porridge", ingredients=[{"name": "Oats"}])
    soup = create_recipe(user, title="Soup", ingredients=[{"name": "Onion"}])
    MealPlanEntry.objects.create(user=user, date=monday, meal="breakfast", recipe=porridge)
    MealPlanEntry.objects.create(user=user, date=monday, meal="dinner", recipe=soup)
    client.force_login(user)
    client.post(SETTINGS, {"meals": ["dinner"]})
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")

    response = api.post(
        reverse("meal-plan-add-to-list"), {"week": monday.isoformat(), "title": "Week shop"}, format="json"
    )

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["Onion"]
