"""An attacker with an own API token puts the IDs of another user's records into the REST API: into every URL that
takes one and into the request bodies that name records. The answer is a 404 or a 400, it shows nothing of the victim,
and no row of the database changes. The collections, the search and the change feed return only own records.

The URLs are read from the URLconf: a new endpoint with an argument fails until it is in API_ATTACKS or has a reason
here.
"""

import pytest
from django.test import Client
from django.urls import reverse

from mampio.tests.attacks.access.requests import API_ATTACKS
from mampio.tests.attacks.helpers import PLANNED_DAY, Records, assert_no_leak, database_snapshot, routes

pytestmark = pytest.mark.django_db

# Endpoints whose argument is not the ID of a record.
NO_RECORD_ID = {"meal-plan-detail": "a date; test_clearing_a_day_keeps_another_users_plan"}
API_ROUTES = [route for route in routes() if route.path.startswith("api/")]


def bearer(person: Records) -> dict[str, str]:
    """The header with the person's personal token."""
    return {"Authorization": f"Bearer {person.token.key}"}


@pytest.fixture
def api_client(attacker) -> Client:
    """A client that sends the attacker's token."""
    return Client(headers=bearer(attacker))


def test_every_endpoint_with_an_argument_is_attacked():
    urls = {(route.name, method) for route in API_ROUTES if route.params and route.name not in NO_RECORD_ID
            for method in route.methods}

    assert urls == set(API_ATTACKS)


@pytest.mark.parametrize("name, method", list(API_ATTACKS))
def test_the_id_of_another_users_record_is_not_found(api_client, victim, name, method):
    before = database_snapshot()

    response = API_ATTACKS[name, method].send(api_client, name, method, victim)

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert_no_leak(response, victim)
    assert database_snapshot() == before


@pytest.mark.parametrize("name, method", list(API_ATTACKS))
def test_the_same_request_works_for_the_owner(victim, name, method):
    """Control: the 404 above is about the owner, not about a request that is wrong anyway."""
    before = database_snapshot()

    response = API_ATTACKS[name, method].send(Client(headers=bearer(victim)), name, method, victim)

    assert response.status_code < 300, response.content
    if method != "get":
        assert database_snapshot() != before


def test_clearing_a_day_keeps_another_users_plan(api_client, attacker, victim):
    response = api_client.delete(reverse("meal-plan-detail", args=[PLANNED_DAY.isoformat()]))

    assert response.status_code == 204
    assert not attacker.user.meal_plan_entries.exists()
    assert victim.user.meal_plan_entries.get() == victim.meal


def foreign_ids_in_bodies(own: Records, victim: Records) -> dict[str, tuple[str, str, dict, int]]:
    """Requests to own records whose body names one of the victim's: method, URL, body and the expected status."""
    week = PLANNED_DAY.isoformat()
    own_list = reverse("shopping-list-detail", args=[own.shopping_list.pk])
    own_item = reverse("shopping-item-detail", args=[own.item.pk])
    line_ids = {"line_ids": [victim.recipe.ingredients.get().pk]}
    return {
        "recipe-to-foreign-list": (
            "post", reverse("recipe-add-to-list", args=[own.recipe.pk]), {"list_id": victim.shopping_list.pk}, 404),
        "week-to-foreign-list": (
            "post", reverse("meal-plan-add-to-list"),
            {"week": week, "shopping_list_id": victim.shopping_list.pk}, 404),
        "plan-foreign-recipe": (
            "put", reverse("meal-plan-detail", args=[week]), {"recipe_id": victim.recipe.pk}, 404),
        "reorder-foreign-lists": (
            "post", reverse("shopping-list-reorder-lists"),
            {"list_ids": [victim.shopping_list.pk, own.shopping_list.pk]}, 400),
        "reorder-foreign-recipes": (
            "post", reverse("recipe-reorder-recipes"), {"recipe_ids": [victim.recipe.pk, own.recipe.pk]}, 400),
        "reorder-foreign-items": (
            "post", reverse("shopping-list-reorder", args=[own.shopping_list.pk]),
            {"item_ids": [own.item.pk, own.completed_item.pk, victim.item.pk]}, 400),
        "reorder-foreign-ingredients": (
            "post", reverse("recipe-reorder-ingredients", args=[own.recipe.pk]), line_ids, 400),
        "foreign-department": ("patch", own_item, {"department": victim.department.code}, 400),
        "give-list-to-victim": ("patch", own_list, {"title": "Gift", "user": victim.user.pk}, 400),
        "new-recipe-for-victim": ("post", reverse("recipe-list"), {"title": "Gift", "user": victim.user.pk}, 400),
        "move-item-to-foreign-list": ("patch", own_item, {"list_id": victim.shopping_list.pk}, 400),
    }


BODY_ATTACKS = [
    "recipe-to-foreign-list", "week-to-foreign-list", "plan-foreign-recipe", "reorder-foreign-lists",
    "reorder-foreign-recipes", "reorder-foreign-items", "reorder-foreign-ingredients", "foreign-department",
    "give-list-to-victim", "new-recipe-for-victim", "move-item-to-foreign-list",
]


@pytest.mark.parametrize("attack", BODY_ATTACKS)
def test_a_foreign_id_in_the_body_is_refused(api_client, attacker, victim, attack):
    method, url, body, status = foreign_ids_in_bodies(attacker, victim)[attack]
    before = database_snapshot()

    response = getattr(api_client, method)(url, body, content_type="application/json")

    assert response.status_code == status, response.content
    # The refusal of an unknown department repeats the name that was sent, which is all it may contain of the victim.
    if attack != "foreign-department":
        assert_no_leak(response, victim)
    assert database_snapshot() == before


COLLECTIONS = [
    "department-list", "article-list", "shopping-item-list", "shopping-list-list", "recipe-list", "meal-plan-list",
    "sync-changes",
]


@pytest.mark.parametrize("name", COLLECTIONS)
def test_collections_hold_only_own_records(api_client, attacker, victim, name):
    query = {"week": PLANNED_DAY.isoformat()} if name == "meal-plan-list" else {}

    response = api_client.get(reverse(name), query)

    assert response.status_code == 200
    assert attacker.word in response.content.decode()
    assert_no_leak(response, victim)


@pytest.mark.parametrize("name", COLLECTIONS[:5])
def test_a_search_for_another_users_words_finds_nothing(api_client, victim, name):
    response = api_client.get(reverse(name), {"q": victim.word})

    assert response.status_code == 200
    assert response.json() == []


def test_items_of_a_foreign_list_are_not_found(api_client, victim):
    response = api_client.get(reverse("shopping-item-list"), {"list_id": victim.shopping_list.pk})

    assert response.status_code == 404
    assert_no_leak(response, victim)


def test_the_change_feed_does_not_report_what_another_user_deleted(api_client, victim):
    cursor = api_client.get(reverse("sync-changes")).json()["cursor"]
    victim.shopping_list.delete()

    assert api_client.get(reverse("sync-changes"), {"since": cursor}).json()["deleted"] == []
