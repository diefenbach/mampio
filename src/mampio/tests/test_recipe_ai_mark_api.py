"""`image_ai_generated` in the REST API and the app's change feed: the apps label AI-generated pictures with it, as the
web app does. Read-only for clients and left out of MCP."""

import json
from datetime import timedelta

import pytest
from asgiref.sync import async_to_sync
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import DeviceToken
from mampio import mcp_server as server
from mampio.models import Recipe
from mampio.services import create_recipe, set_owned_recipe_image
from mampio.tests.gemini import png
from mampio.tests.test_mcp import authorization_context
from mampio.tests.test_recipe_editor import editor_data
from mampio.tests.tokens import token_for

pytestmark = pytest.mark.django_db(transaction=True)

SYNC_URL = "/api/v1/sync/changes/"


@pytest.fixture
def api(user) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {DeviceToken.issue(user, 'iPhone')}")
    return client


@pytest.fixture
def recipe(user) -> Recipe:
    return create_recipe(user, title="Lentil soup")


@pytest.fixture
def generated(user, recipe) -> Recipe:
    """The recipe with an AI-generated picture."""
    return set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((20, 20)), ai_generated=True)


def marks(api: APIClient, recipe: Recipe) -> list[bool]:
    """The mark in every place an app reads the recipe from: detail, list, summary list and change feed."""
    return [
        api.get(f"/api/v1/recipes/{recipe.pk}/").json()["image_ai_generated"],
        api.get("/api/v1/recipes/").json()[0]["image_ai_generated"],
        api.get("/api/v1/recipes/", {"summary": True}).json()[0]["image_ai_generated"],
        api.get(SYNC_URL).json()["recipes"][0]["image_ai_generated"],
    ]


def cursor_after_an_hour_without_changes(api: APIClient) -> str:
    """Return a cursor since which no recipe has changed."""
    Recipe.objects.update(updated_at=timezone.now() - timedelta(hours=1))
    cursor = api.get(SYNC_URL).json()["cursor"]
    assert api.get(SYNC_URL, {"since": cursor}).json()["recipes"] == []
    return cursor


def synced_marks(api: APIClient, cursor: str) -> list[tuple[bool, bool]]:
    """Whether each recipe changed since the cursor has a picture, and its mark."""
    recipes = api.get(SYNC_URL, {"since": cursor}).json()["recipes"]
    return [(bool(recipe["picture_url"]), recipe["image_ai_generated"]) for recipe in recipes]


def test_a_generated_picture_is_marked_everywhere(api, generated):
    assert marks(api, generated) == [True] * 4


def test_no_picture_and_an_own_picture_are_not_marked(api, user, recipe):
    assert marks(api, recipe) == [False] * 4

    set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((20, 20)))

    assert marks(api, recipe) == [False] * 4


def test_a_mark_left_without_a_picture_is_not_reported(api, recipe):
    """An editor opened before the picture was generated saves its empty picture and leaves the mark behind."""
    Recipe.objects.filter(pk=recipe.pk).update(image_ai_generated=True)

    assert marks(api, recipe) == [False] * 4


@pytest.mark.parametrize("method", ["patch", "put"])
def test_a_client_cannot_change_the_mark(api, generated, method):
    response = getattr(api, method)(
        f"/api/v1/recipes/{generated.pk}/", {"title": "Changed", "image_ai_generated": False}, format="json"
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_input"
    generated.refresh_from_db()
    assert (generated.title, generated.image_ai_generated) == ("Lentil soup", True)


def test_a_client_cannot_create_a_recipe_with_the_mark(api):
    response = api.post("/api/v1/recipes/", {"title": "Soup", "image_ai_generated": True}, format="json")

    assert response.status_code == 400
    assert not Recipe.objects.exists()


def test_generating_a_picture_brings_the_recipe_into_the_change_feed(gemini, api, client, user, recipe):
    cursor = cursor_after_an_hour_without_changes(api)
    client.force_login(user)

    client.post(reverse("mampio:recipe-generate-picture", args=[recipe.pk]))

    assert synced_marks(api, cursor) == [(True, True)]


def upload_through_the_api(api, client, recipe):
    upload = SimpleUploadedFile("own.png", png((20, 20)))
    assert api.put(f"/api/v1/recipes/{recipe.pk}/image/", {"image": upload}, format="multipart").status_code == 200


def upload_in_the_editor(api, client, recipe):
    upload = SimpleUploadedFile("own.png", png((20, 20)), "image/png")
    url = reverse("mampio:recipe-update", args=[recipe.pk])
    assert client.post(url, editor_data(recipe, image=upload)).status_code == 302


def download_from_an_image_url(api, client, recipe):
    body = {"image_url": "https://example.com/soup.jpg"}
    assert api.patch(f"/api/v1/recipes/{recipe.pk}/", body, format="json").status_code == 200


def clear_in_the_editor(api, client, recipe):
    url = reverse("mampio:recipe-update", args=[recipe.pk])
    assert client.post(url, editor_data(recipe, **{"image-clear": "on"})).status_code == 302


@pytest.mark.parametrize(("change", "has_picture"), [
    (upload_through_the_api, True), (upload_in_the_editor, True), (download_from_an_image_url, True),
    (clear_in_the_editor, False),
])
def test_replacing_or_removing_a_generated_picture_brings_the_recipe_into_the_change_feed(
    image_server, api, client, user, generated, change, has_picture
):
    cursor = cursor_after_an_hour_without_changes(api)
    client.force_login(user)
    generated.refresh_from_db()

    change(api, client, generated)

    assert synced_marks(api, cursor) == [(has_picture, False)]


def test_mcp_keeps_its_recipes_without_the_mark(user, generated):
    call = async_to_sync(server.mcp._tool_manager.call_tool)
    context = authorization_context(token_for(user))

    single, _picture = call("get_recipe", {"recipe_id": generated.pk}, context)
    results = [single, *call("list_recipes", {}, context)]

    assert [result["id"] for result in results] == [generated.pk] * 2
    assert all("image_ai_generated" not in result for result in results)


def test_the_schema_describes_the_mark_as_read_only(client):
    schema = json.loads(client.get(reverse("api-schema"), headers={"Accept": "application/json"}, secure=True).content)

    field = schema["components"]["schemas"]["Recipe"]["properties"]["image_ai_generated"]
    assert (field["type"], field["readOnly"]) == ("boolean", True)
