"""Malformed input: a signed-in attacker (or a scanner) sends values that are no numbers, dates or JSON. Mampio answers
with a page or a client error, never with a server error, and changes nothing.

A server error leaks nothing, but every one writes a traceback to the log and to Sentry, so a scanner could flood them
and hide real errors.
"""

import pytest
from django.test import Client
from django.urls import reverse

from mampio.tests.attacks.helpers import PLANNED_DAY, database_snapshot

pytestmark = pytest.mark.django_db

HUGE = "9" * 30
TOO_LONG = "9" * 5000  # Python refuses to read a number of more than 4300 digits
NESTED = "[" * 100_000  # deeper than Python's JSON parser follows
READABLE_NESTED = "[" * 40_000 + "]" * 40_000  # the parser follows, but writing the value out again fails
JSON = "application/json"


@pytest.mark.parametrize("name, query", [
    ("mampio:planner", {"week": "no date"}), ("mampio:planner", {"week": "9999-12-31"}),
    ("mampio:planner", {"week": "0001-01-01"}), ("mampio:settings", {"list": "abc"}),
    ("mampio:settings", {"list": "²"}), ("mampio:articles", {"list": "²"}), ("mampio:departments", {"list": "²"}),
    pytest.param("mampio:articles", {"list": TOO_LONG}, id="too long number"),
    ("mampio:recipe-cook", {"step": "abc"}), ("mampio:recipe-cook", {"step": HUGE}),
    ("mampio:recipe-detail", {"servings": "abc"}), ("mampio:recipe-detail", {"servings": HUGE}),
])
def test_a_page_ignores_a_junk_query(attacker_client, attacker, name, query):
    attacker.recipe.servings = 2  # only then the page reads the servings
    attacker.recipe.save()
    url = reverse(name, args=[attacker.recipe.pk] if "recipe" in name else [])

    assert attacker_client.get(url, query).status_code == 200


@pytest.mark.parametrize("name, body", [
    ("list-reorder", "no json"), ("list-reorder", "[]"), ("list-reorder", '{"list_ids": [null]}'),
    ("list-reorder", '{"list_ids": ["abc"]}'), ("list-reorder", f'{{"list_ids": [{HUGE}]}}'),
    ("recipe-reorder", "no json"), ("recipe-reorder", "[]"), ("recipe-reorder", '{"recipe_ids": [null]}'),
    ("list-hide-completed", "no json"), ("list-hide-completed", "[]"), ("list-hide-completed", '{"hide": "yes"}'),
    ("list-reorder", '{"list_ids": [Infinity]}'), ("list-reorder", '{"list_ids": [1e400]}'),
    ("recipe-reorder", '{"recipe_ids": [Infinity]}'), ("recipe-reorder", '{"recipe_ids": [1e400]}'),
    *(pytest.param(name, NESTED, id=f"{name}-nested")
      for name in ("list-reorder", "recipe-reorder", "list-hide-completed", "passkey-create")),
    pytest.param("passkey-create", f'{{"credential": {READABLE_NESTED}}}', id="passkey-create-readable-nested"),
    ("passkey-create", "no json"), ("passkey-create", "[]"), ("passkey-create", '{"credential": {}}'),
])
def test_a_junk_json_body_is_refused(attacker_client, attacker, name, body):
    if name == "passkey-create":  # only for users without a passkey
        attacker.passkey.delete()
    url = reverse(f"mampio:{name}", args=[attacker.shopping_list.pk] if name == "list-hide-completed" else [])
    before = database_snapshot()

    response = attacker_client.post(url, body, content_type=JSON)

    assert response.status_code == 400
    assert database_snapshot() == before


@pytest.mark.parametrize("name, data", [
    ("import-json", {"json_data": "no json"}), ("import-json", {"json_data": "null"}),
    ("import-json", {"json_data": '{"lists": [1]}'}), ("import-json", {"json_data": '{"recipes": 1}'}),
    pytest.param("import-json", {"json_data": NESTED}, id="import nested"),
    pytest.param("import-json", {"json_data": f'{{"title": {READABLE_NESTED}}}'}, id="import readable nested"),
    pytest.param("import-json", {"json_data": f'{{"title": "x", "servings": {TOO_LONG}}}'}, id="import too long number"),
    ("export-json", {"lists": HUGE}),
])
def test_a_junk_form_is_shown_again(attacker_client, name, data):
    before = database_snapshot()

    response = attacker_client.post(reverse(f"mampio:{name}"), data)

    assert response.status_code == 200
    assert response.context["form"].errors
    assert database_snapshot() == before


@pytest.mark.parametrize("day, meal", [("no-date", "dinner"), ("2027-13-45", "dinner"), (PLANNED_DAY, "midnight")])
def test_clearing_a_junk_day_or_meal_changes_nothing(attacker_client, day, meal):
    before = database_snapshot()

    response = attacker_client.post(reverse("mampio:planner-clear", args=[day]), {"meal": meal})

    assert response.status_code == 302
    assert database_snapshot() == before


@pytest.mark.parametrize("method, path, headers", [
    ("get", "/api/v1/sync/changes/?since=no-date", {}),
    ("delete", "/api/v1/meal-planner/2027-13-45/", {}),
    ("post", "/api/v1/shopping-lists/", {"Idempotency-Key": "x" * 256}),
])
def test_the_api_refuses_junk(attacker, method, path, headers):
    api = Client(headers={"Authorization": f"Bearer {attacker.token.key}"})
    before = database_snapshot()

    response = api.generic(method.upper(), path, '{"title": "x"}', content_type=JSON, headers=headers)

    assert response.status_code == 400
    assert database_snapshot() == before


@pytest.mark.parametrize("body", [NESTED, f'{{"title": {READABLE_NESTED}}}'], ids=["unreadable", "readable"])
def test_the_api_refuses_deeply_nested_json(attacker, body):
    api = Client(headers={"Authorization": f"Bearer {attacker.token.key}"})
    before = database_snapshot()

    response = api.post("/api/v1/recipes/", body, content_type=JSON)

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    assert database_snapshot() == before
