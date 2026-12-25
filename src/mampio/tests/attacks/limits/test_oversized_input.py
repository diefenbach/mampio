"""Oversized input: texts, numbers, pages and pictures above the limits, through the web forms, the import, the REST
API and the MCP server. All of it is refused and nothing is stored.

The limits are written out here as the attacker meets them. The number of records, and how often expensive work runs,
are in test_workload_limits.py.
"""

import base64
import io
import json
from collections.abc import Callable

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from PIL import Image

from mampio.tests.attacks.helpers import Records, database_snapshot, tool_error
from mampio.tests.gemini import png
from mampio.tests.mcp_client import mcp_http

pytestmark = pytest.mark.django_db(transaction=True)

MB = 1024 * 1024
JSON = "application/json"


def recipe(**fields: object) -> dict:
    """A recipe that is valid without `fields`."""
    return {"title": "Soup", **fields}


RECIPES = {
    "title": recipe(title="x" * 256),
    "description": recipe(description="x" * 5001),
    "image address": recipe(image_url="https://example.com/" + "x" * 481),
    "servings": recipe(servings=101),
    "calories": recipe(calories=2147483648),
    "ingredient": recipe(ingredients=[{"name": "x" * 256}]),
    "quantity": recipe(ingredients=[{"name": "Salt", "quantity": "x" * 101}]),
    "step": recipe(steps=[{"text": "x" * 2001}]),
}
LISTS = {
    "title": {"title": "x" * 256, "date": "2027-01-06"},
    "item": {"title": "Shop", "date": "2027-01-06", "items": [{"name": "x" * 256}]},
    "quantity": {"title": "Shop", "date": "2027-01-06", "items": [{"name": "Salt", "quantity": "x" * 101}]},
}
RECORDS = [("recipe", name, record) for name, record in RECIPES.items()]
RECORDS += [("list", name, record) for name, record in LISTS.items()]


def call(person: Records, tool: str, arguments: dict) -> dict:
    """Call an MCP tool with the person's token and return the result."""
    with mcp_http() as rpc:
        return rpc("tools/call", {"name": tool, "arguments": arguments}, authorization=f"Bearer {person.token.key}")


@pytest.fixture
def api(attacker) -> Client:
    """A client that sends the attacker's token."""
    return Client(headers={"Authorization": f"Bearer {attacker.token.key}"})


@pytest.mark.parametrize("kind, name, record", RECORDS, ids=[f"{kind}-{name}" for kind, name, _ in RECORDS])
def test_an_oversized_record_is_refused_by_api_import_and_mcp(attacker, attacker_client, api, kind, name, record):
    collection, tool, key = {
        "recipe": ("recipe-list", "create_recipe", "recipes"),
        "list": ("shopping-list-list", "create_shopping_list", "lists"),
    }[kind]
    before = database_snapshot()

    created = api.post(reverse(collection), record, content_type=JSON)
    imported = attacker_client.post(reverse("mampio:import-json"), {"json_data": json.dumps({key: [record]})})
    called = call(attacker, tool, record)

    assert created.status_code == 400
    assert imported.context["form"].errors
    assert called["isError"] is True
    assert database_snapshot() == before


@pytest.mark.parametrize("name, field, value", [
    ("recipe-create", "title", "x" * 256), ("recipe-create", "description", "x" * 5001),
    ("recipe-create", "servings", "101"), ("create", "title", "x" * 256), ("item-create", "name", "x" * 256),
    ("item-create", "quantity", "x" * 101),
])
def test_an_oversized_text_is_refused_by_the_forms(attacker, attacker_client, name, field, value):
    url = reverse(f"mampio:{name}", args=[attacker.shopping_list.pk] if name == "item-create" else [])
    valid = {"title": "Soup", "name": "Salt", "date": "2027-01-06"}
    before = database_snapshot()

    response = attacker_client.post(url, {**valid, field: value})

    assert field in response.context["form"].errors
    assert database_snapshot() == before


def heavy(megabytes: int) -> bytes:
    """A valid picture followed by zeros, just above this many megabytes."""
    return png((4, 4)) + b"\0" * (megabytes * MB)


def bomb() -> bytes:
    """A small file (some kilobytes) of 64 million pixels, which would take hundreds of megabytes decoded."""
    buffer = io.BytesIO()
    Image.new("1", (8000, 8000)).save(buffer, "PNG")
    return buffer.getvalue()


Picture = Callable[[], bytes]


@pytest.mark.parametrize("picture", [lambda: heavy(5), bomb], ids=["bytes", "pixels"])
def test_an_oversized_picture_is_refused_by_the_api(attacker, api, picture: Picture):
    data = picture()
    before = database_snapshot()

    uploaded = api.put(
        reverse("recipe-image", args=[attacker.recipe.pk]),
        b"--x\r\nContent-Disposition: form-data; name=\"image\"; filename=\"a.png\"\r\n\r\n" + data + b"\r\n--x--\r\n",
        content_type="multipart/form-data; boundary=x",
    )

    assert uploaded.status_code == 400
    assert "too large" in uploaded.json()["image"]
    assert database_snapshot() == before


@pytest.mark.parametrize("picture", [lambda: heavy(5), bomb], ids=["bytes", "pixels"])
def test_an_oversized_picture_is_refused_by_mcp(attacker, picture: Picture):
    before = database_snapshot()

    called = call(
        attacker, "set_recipe_image",
        {"recipe_id": attacker.recipe.pk, "image_base64": base64.b64encode(picture()).decode()},
    )

    assert "too large" in tool_error(called)["message"]
    assert database_snapshot() == before


@pytest.mark.parametrize("picture", [lambda: heavy(20), bomb], ids=["bytes", "pixels"])
def test_an_oversized_picture_is_refused_by_the_form(attacker_client, media_folder, picture: Picture):
    before, files = database_snapshot(), sorted(media_folder.rglob("*"))

    response = attacker_client.post(
        reverse("mampio:recipe-create"), {"title": "Soup", "image": SimpleUploadedFile("a.png", picture(), "image/png")}
    )

    assert "too large" in response.context["form"].errors["image"][0]
    assert database_snapshot() == before
    assert sorted(media_folder.rglob("*")) == files


def test_a_page_of_a_collection_has_a_largest_size(attacker, api):
    response = api.get(reverse("recipe-list"), {"limit": 201})
    called = call(attacker, "list_recipes", {"limit": 201})

    assert response.status_code == 400
    assert called["isError"] is True


@pytest.mark.parametrize("words", ["e " * 1000, "e" * 100_000], ids=["many words", "long word"])
def test_an_oversized_search_is_cut(attacker_client, words):
    """Every word is one more condition on every recipe: 50,000 of them kept a worker busy for minutes."""
    response = attacker_client.get(reverse("mampio:recipes"), {"q": words})

    assert response.status_code == 200
    assert response.context["search_query"] == words[:255]
