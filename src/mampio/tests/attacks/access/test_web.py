"""An attacker with an ordinary account puts the IDs of another user's records into the web UI: into every URL that
takes one, as a plain and as an HTMX request, and into the forms that name records. The answer is a 404 or a refused
form, it shows nothing of the victim, and no row of the database changes.

The URLs are read from the URLconf: a new URL with an argument fails until it is in WEB_ATTACKS or has a reason here.
"""

import json

import pytest
from django.urls import reverse

from mampio.models import Article, Department, RecipeIngredient, RecipeStep, ShoppingItem, Tombstone
from mampio.tests.attacks.access.requests import WEB_ATTACKS, formset
from mampio.tests.attacks.helpers import HTMX, PLANNED_DAY, assert_no_leak, database_snapshot, routes

pytestmark = pytest.mark.django_db

# URLs whose argument is not the ID of a record.
NO_RECORD_ID = {
    "mampio:planner-clear": "a date; test_clearing_a_day_keeps_another_users_plan",
    "recipe-public": "the secret share token; test_share_links.py",
    "account_confirm_email": "allauth's signed key from the confirmation mail",
    "account_reset_password_from_key": "allauth's signed key from the reset mail",
}
WEB_ROUTES = [route for route in routes() if not route.path.startswith("api/")]
PLANNER_WEEK = {"week_start": PLANNED_DAY.isoformat()}


def test_every_web_url_with_an_argument_is_attacked():
    urls = {(route.name, method) for route in WEB_ROUTES if route.params and route.name not in NO_RECORD_ID
            for method in route.methods}

    assert urls == set(WEB_ATTACKS)


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
@pytest.mark.parametrize("name, method", list(WEB_ATTACKS))
def test_the_id_of_another_users_record_is_not_found(attacker_client, victim, gemini, name, method, headers):
    before = database_snapshot()

    response = WEB_ATTACKS[name, method].send(attacker_client, name, method, victim, **headers)

    assert response.status_code == 404
    assert_no_leak(response, victim)
    assert database_snapshot() == before
    assert gemini.requests == []


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
@pytest.mark.parametrize("name, method", list(WEB_ATTACKS))
def test_the_same_request_works_for_the_owner(victim_client, victim, gemini, name, method, headers):
    """Control: the 404 above is about the owner, not about a request that is wrong anyway."""
    before = database_snapshot()

    response = WEB_ATTACKS[name, method].send(victim_client, name, method, victim, **headers)

    assert response.status_code < 400
    if method in {"post", "delete"}:
        assert database_snapshot() != before


@pytest.mark.parametrize("foreign", ["list", "item"])
def test_an_own_list_does_not_open_a_foreign_item_and_the_other_way_round(attacker_client, attacker, victim, foreign):
    lists = victim if foreign == "list" else attacker
    items = victim if foreign == "item" else attacker
    before = database_snapshot()

    response = attacker_client.post(
        reverse("mampio:item-toggle", args=[lists.shopping_list.pk, items.item.pk]), headers=HTMX
    )

    assert response.status_code == 404
    assert database_snapshot() == before


def test_clearing_a_day_keeps_another_users_plan(attacker_client, attacker, victim):
    attacker_client.post(reverse("mampio:planner-clear", args=[PLANNED_DAY.isoformat()]))

    assert not attacker.user.meal_plan_entries.exists()
    assert victim.user.meal_plan_entries.get() == victim.meal


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["plain", "htmx"])
def test_a_foreign_recipe_cannot_be_planned(attacker_client, victim, headers):
    before = database_snapshot()

    response = attacker_client.post(
        reverse("mampio:planner-assign"),
        {"date": "2027-01-07", "meal": "lunch", "recipe": victim.recipe.pk, **PLANNER_WEEK}, headers=headers,
    )

    assert_no_leak(response, victim)
    assert database_snapshot() == before


def test_the_planned_week_cannot_be_added_to_a_foreign_list(attacker_client, victim):
    before = database_snapshot()

    response = attacker_client.post(
        reverse("mampio:planner-add-to-list"), {"shopping_list": victim.shopping_list.pk, **PLANNER_WEEK}
    )

    assert response.status_code == 422
    assert_no_leak(response, victim)
    assert database_snapshot() == before


def test_an_own_recipe_cannot_be_added_to_a_foreign_list(attacker_client, attacker, victim):
    before = database_snapshot()

    response = attacker_client.post(
        reverse("mampio:recipe-add-to-list", args=[attacker.recipe.pk]), {"shopping_list": victim.shopping_list.pk}
    )

    assert response.status_code == 422
    assert_no_leak(response, victim)
    assert database_snapshot() == before


def test_an_export_leaves_foreign_records_out(attacker_client, attacker, victim):
    response = attacker_client.post(reverse("mampio:export-json"), {
        "lists": [attacker.shopping_list.pk, victim.shopping_list.pk],
        "recipes": [attacker.recipe.pk, victim.recipe.pk],
    })

    exported = json.loads(response.content)
    assert [record["title"] for record in exported["lists"]] == [attacker.shopping_list.title]
    assert [record["title"] for record in exported["recipes"]] == [attacker.recipe.title]
    assert_no_leak(response, victim)


def test_an_export_of_only_foreign_records_is_refused(attacker_client, victim):
    response = attacker_client.post(
        reverse("mampio:export-json"), {"lists": [victim.shopping_list.pk], "recipes": [victim.recipe.pk]}
    )

    assert response["Content-Type"].startswith("text/html")
    assert_no_leak(response, victim)


@pytest.mark.parametrize("name, field, kind", [
    ("mampio:list-reorder", "list_ids", "shopping_list"), ("mampio:recipe-reorder", "recipe_ids", "recipe"),
])
def test_foreign_records_cannot_be_reordered(attacker_client, attacker, victim, name, field, kind):
    before = database_snapshot()

    response = attacker_client.post(
        reverse(name), {field: [getattr(victim, kind).pk, getattr(attacker, kind).pk]},
        content_type="application/json",
    )

    assert response.status_code == 400
    assert database_snapshot() == before


@pytest.mark.parametrize("delete", ["", "on"], ids=["change", "delete"])
@pytest.mark.parametrize("editor", ["items", "ingredients", "steps", "articles", "departments"])
def test_an_own_editor_does_not_save_a_foreign_line(attacker_client, attacker, victim, editor, delete):
    """The attacker opens the editor of an own record and swaps the hidden ID of a line for the victim's."""
    own_recipe, foreign_recipe = attacker.recipe, victim.recipe
    line = {"name": "hacked", "ORDER": 1, "DELETE": delete}
    step = {"text": "hacked", "ORDER": 1, "DELETE": delete}
    urls = {
        "items": reverse("mampio:update", args=[attacker.shopping_list.pk]),
        "ingredients": reverse("mampio:recipe-update", args=[own_recipe.pk]),
        "steps": reverse("mampio:recipe-update", args=[own_recipe.pk]),
        "articles": reverse("mampio:articles"),
        "departments": reverse("mampio:departments"),
    }
    data = {
        "items": {"title": "Mine", "date": "2027-01-06", **formset("items", {"id": victim.item.pk, **line})},
        "ingredients": {
            "title": "Mine", **formset("ingredients", {"id": foreign_recipe.ingredients.get().pk, **line}),
            **formset("steps"),
        },
        "steps": {
            "title": "Mine", **formset("steps", {"id": foreign_recipe.steps.get().pk, **step}),
            **formset("ingredients"),
        },
        "articles": formset("articles", {"id": victim.article.pk, **line}),
        "departments": formset("departments", {"id": victim.department.pk, **line}),
    }
    before = database_snapshot()

    response = attacker_client.post(urls[editor], data[editor])

    # The list and recipe editors save their own fields and skip a deleted line whose ID they do not know.
    if not (delete and editor in {"items", "ingredients", "steps"}):
        assert response.status_code == 422
    assert_no_leak(response, victim)
    after = database_snapshot()
    for model in (ShoppingItem, RecipeIngredient, RecipeStep, Article, Department, Tombstone):
        assert after[model._meta.label] == before[model._meta.label]


def test_a_foreign_list_is_not_named_as_the_page_to_return_to(attacker_client, victim):
    for name in ("mampio:settings", "mampio:articles", "mampio:departments"):
        response = attacker_client.get(reverse(name), {"list": victim.shopping_list.pk})

        assert response.status_code == 200
        assert_no_leak(response, victim)
        assert reverse("mampio:detail", args=[victim.shopping_list.pk]) not in response.content.decode()


# The pages without an argument that show the user's own records.
PAGES_WITH_RECORDS = {
    "mampio:home", "mampio:list", "mampio:planner", "mampio:recipes", "mampio:departments", "mampio:articles",
    "mampio:export-json", "mampio:settings",
}
PAGES = [route.name for route in WEB_ROUTES if route.name.startswith("mampio:") and not route.params
         and "get" in route.methods]


@pytest.mark.parametrize("name", sorted(PAGES_WITH_RECORDS))
def test_no_page_shows_another_users_records(attacker_client, victim, name):
    response = attacker_client.get(reverse(name), {"week": PLANNED_DAY.isoformat()})

    assert response.status_code == 200
    assert_no_leak(response, victim)


def test_every_page_with_records_is_attacked(victim_client, victim):
    """The victim opens every page without an argument; those that show a record must be in PAGES_WITH_RECORDS."""
    shown = {
        name for name in PAGES
        if victim.word in victim_client.get(reverse(name), {"week": PLANNED_DAY.isoformat()}).content.decode()
    }

    assert shown == PAGES_WITH_RECORDS
