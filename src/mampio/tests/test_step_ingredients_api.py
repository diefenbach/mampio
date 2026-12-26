"""The `ingredients` of each recipe step in the REST API and the app's change feed: the same chips as the web cooking
mode, computed by the server and read-only for clients."""

import json

import pytest
from asgiref.sync import async_to_sync
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework.test import APIClient

from accounts.models import DeviceToken
from mampio import mcp_server as server
from mampio.models import Recipe
from mampio.services import create_recipe, export_records
from mampio.tests.test_mcp import authorization_context
from mampio.tests.tokens import token_for

pytestmark = pytest.mark.django_db

SYNC_URL = "/api/v1/sync/changes/"
INGREDIENTS = [
    {"name": "Seitan", "quantity": "400 g"},
    {"name": "Oregano, getrocknet", "quantity": "2 TL"},
    {"name": "Paprika, rot", "quantity": "1"},
    {"name": "Petersilie", "quantity": ""},
]
STEPS = [
    "300 g Seitan in Streifen schneiden, mit 1 TL Oregano mischen.",
    "Pfanne erhitzen.",
    "Seitan und Paprika anbraten. Mit dem restlichen Oregano und Petersilie bestreuen.",
]
NEEDED = [
    [{"index": 0, "quantity": "300 g", "partly": False}, {"index": 1, "quantity": "1 TL", "partly": False}],
    [],
    [
        {"index": 0, "quantity": "400 g", "partly": True},
        {"index": 1, "quantity": "remaining", "partly": False},
        {"index": 2, "quantity": "1", "partly": False},
        {"index": 3, "quantity": "", "partly": False},
    ],
]


@pytest.fixture
def api(user) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {DeviceToken.issue(user, 'iPhone')}")
    return client


@pytest.fixture
def recipe(user) -> Recipe:
    return create_recipe(user, title="Gyros-Pfanne", ingredients=INGREDIENTS, steps=STEPS)


def needed(recipe: dict) -> list[list[dict]]:
    return [step["ingredients"] for step in recipe["steps"]]


def test_the_detail_the_list_and_the_change_feed_name_the_ingredients_of_each_step(api, recipe):
    detail = api.get(f"/api/v1/recipes/{recipe.pk}/").json()
    [listed] = api.get("/api/v1/recipes/").json()
    [synced] = api.get(SYNC_URL).json()["recipes"]

    assert needed(detail) == NEEDED
    assert needed(listed) == NEEDED
    assert needed(synced) == NEEDED


@pytest.mark.parametrize(
    ("quantity", "shown"),
    [("nach Geschmack", ""), ("etwas", ""), ("optional", ""), ("½", "½"), ("½ Bund", "½ Bund"), ("ca. 3 EL", "ca. 3 EL")],
)
def test_a_partly_used_ingredient_gives_its_full_quantity_only_when_that_has_a_number(api, user, quantity, shown):
    recipe = create_recipe(
        user,
        title="Salat",
        ingredients=[{"name": "Petersilie", "quantity": quantity}],
        steps=["Petersilie hacken.", "Mit 1 EL Petersilie bestreuen.", "Petersilie dazu reichen."],
    )
    partly = [{"index": 0, "quantity": shown, "partly": True}]
    own = [{"index": 0, "quantity": "1 EL", "partly": False}]

    detail = api.get(f"/api/v1/recipes/{recipe.pk}/").json()
    [synced] = api.get(SYNC_URL).json()["recipes"]

    assert needed(detail) == [partly, own, partly]
    assert needed(synced) == [partly, own, partly]


def test_created_changed_and_imported_recipes_answer_with_the_ingredients_of_each_step(api):
    body = {"title": "Gyros-Pfanne", "ingredients": INGREDIENTS, "steps": [{"text": text} for text in STEPS]}

    created = api.post("/api/v1/recipes/", body, format="json").json()
    changed = api.patch(
        f"/api/v1/recipes/{created['id']}/", {"steps": [{"text": "Petersilie hacken."}]}, format="json"
    ).json()
    [imported] = api.post("/api/v1/recipes/import_json/", [body], format="json").json()

    assert needed(created) == NEEDED
    assert needed(changed) == [[{"index": 3, "quantity": "", "partly": False}]]
    assert needed(imported) == NEEDED


def test_the_index_follows_the_order_of_the_returned_ingredients(api, recipe):
    ids = [line.pk for line in recipe.ingredients.all()]

    reordered = api.post(
        f"/api/v1/recipes/{recipe.pk}/reorder-ingredients/", {"line_ids": ids[::-1]}, format="json"
    ).json()

    names = [
        [reordered["ingredients"][need["index"]]["name"] for need in step["ingredients"]]
        for step in reordered["steps"]
    ]
    assert names == [
        ["Oregano, getrocknet", "Seitan"], [], ["Petersilie", "Paprika, rot", "Oregano, getrocknet", "Seitan"],
    ]


def test_the_word_for_the_rest_follows_the_language_of_the_request(api, recipe):
    german = api.get(SYNC_URL, headers={"Accept-Language": "de"}).json()["recipes"][0]
    english = api.get(SYNC_URL, headers={"Accept-Language": "en"}).json()["recipes"][0]

    assert needed(german)[2][1]["quantity"] == "Rest"
    assert needed(english)[2][1]["quantity"] == "remaining"


@pytest.mark.parametrize("method", ["patch", "put"])
def test_sending_the_field_back_is_refused_like_every_read_only_field(api, recipe, method):
    step = {"text": "Neu.", "ingredients": [{"index": 0, "quantity": "1", "partly": False}]}

    response = getattr(api, method)(
        f"/api/v1/recipes/{recipe.pk}/", {"title": "Neu", "steps": [step]}, format="json"
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    assert "Unsupported update field." in json.dumps(response.json()["steps"])
    recipe.refresh_from_db()
    assert recipe.title == "Gyros-Pfanne"
    assert [line.text for line in recipe.steps.all()] == STEPS


@pytest.mark.parametrize("url", [SYNC_URL, "/api/v1/recipes/"])
def test_more_recipes_need_no_more_queries(api, user, recipe, url):
    def queries() -> int:
        with CaptureQueriesContext(connection) as captured:
            assert api.get(url).status_code == 200
        return len(captured)

    queries()  # The first request with a token also stores when it was used.
    one = queries()
    for number in range(4):
        create_recipe(user, title=f"Rezept {number}", ingredients=INGREDIENTS, steps=STEPS)

    assert queries() == one


def test_a_recipe_without_prefetched_lines_is_read_once(api, recipe):
    """Marking a favourite returns a freshly read recipe: its lines must not be queried again for the matching."""
    with CaptureQueriesContext(connection) as captured:
        response = api.post(f"/api/v1/recipes/{recipe.pk}/favorite/", {"is_favorite": True}, format="json")

    assert needed(response.json()) == NEEDED
    reads = [query["sql"] for query in captured if 'FROM "shopping_recipestep"' in query["sql"]]
    assert len(reads) <= 2  # get_object's prefetch and the answer


def test_the_export_leaves_the_field_out_and_can_be_imported_again(api, recipe):
    [exported] = json.loads(json.dumps(export_records(recipes=[recipe])))["recipes"]

    response = api.post("/api/v1/recipes/import_json/", {"recipes": [exported]}, format="json")

    assert exported["steps"] == [{"text": text} for text in STEPS]
    assert response.status_code == 201
    assert needed(response.json()[0]) == NEEDED


@pytest.mark.django_db(transaction=True)
def test_mcp_keeps_its_steps_without_the_field(user, recipe):
    """An assistant reads the text itself; the guess would only cost it context."""
    context = authorization_context(token_for(user))

    [listed] = async_to_sync(server.mcp._tool_manager.call_tool)("list_recipes", {}, context)

    assert [set(step) for step in listed["steps"]] == [{"id", "text", "position"}] * 3


def test_the_schema_describes_the_field_as_read_only(client):
    schema = json.loads(client.get(reverse("api-schema"), headers={"Accept": "application/json"}, secure=True).content)

    field = schema["components"]["schemas"]["RecipeStep"]["properties"]["ingredients"]
    assert field["readOnly"] is True
    name = field["items"]["$ref"].rsplit("/", 1)[1]
    assert set(schema["components"]["schemas"][name]["properties"]) == {"index", "quantity", "partly"}
