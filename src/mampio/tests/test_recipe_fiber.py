"""Fiber per whole dish: stored, shown, exported and validated like the other nutrition values."""

import base64
import json
import re
import zlib

import pytest
from django.urls import reverse
from mcp.server.mcpserver.exceptions import ToolError
from rest_framework.authtoken.models import Token

from mampio import mcp_server as server
from mampio.models import Recipe
from mampio.services import create_recipe
from mampio.tests.language import browser_language
from mampio.tests.test_mcp import authorization_context
from mampio.tests.test_recipe_editor import editor_data
from mampio.validation import COUNT_LIMIT

pytestmark = pytest.mark.django_db

INVALID_FIBER = [-1, COUNT_LIMIT + 1]


def pdf_text(pdf: bytes) -> str:
    """Return the decoded page content streams of a ReportLab PDF."""
    pages = []
    for match in re.finditer(rb"/Filter \[ /ASCII85Decode /FlateDecode \] /Length (\d+)\s*>>\s*stream\r?\n", pdf):
        raw = pdf[match.end():match.end() + int(match.group(1))]
        pages.append(zlib.decompress(base64.a85decode(raw.split(b"~>")[0])).decode("latin-1"))
    return "\n".join(pages)


def api_headers(user):
    return {"HTTP_AUTHORIZATION": f"Bearer {Token.objects.create(user=user).key}"}


def test_recipe_form_stores_fiber_and_detail_shows_it_after_carbohydrates(client, user):
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-create"), {
        "title": "Lentil soup", "description": "", "image_url": "", "carbohydrates": "55", "fiber": "8",
    })

    recipe = Recipe.objects.get(user=user, title="Lentil soup")
    assert response.status_code == 302
    assert recipe.fiber == 8
    detail = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
    assert detail.index("55 g carbohydrates") < detail.index("8 g fiber")
    with browser_language(client, "de"):
        german = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
    assert "8 g Ballaststoffe" in german


def test_recipe_editor_shows_and_changes_fiber(client, user):
    recipe = create_recipe(user, title="Soup", fiber=3, ingredients=[{"name": "Lentils"}], steps=["Cook"])
    client.force_login(user)

    form = client.get(reverse("mampio:recipe-update", args=[recipe.pk])).content.decode()
    assert 'name="fiber"' in form
    with browser_language(client, "de"):
        assert "Ballaststoffe (g)" in client.get(reverse("mampio:recipe-update", args=[recipe.pk])).content.decode()

    response = client.post(reverse("mampio:recipe-update", args=[recipe.pk]), editor_data(recipe, fiber="12"))
    assert response.status_code == 302
    recipe.refresh_from_db()
    assert recipe.fiber == 12


def test_detail_without_fiber_shows_no_fiber(client, user):
    recipe = create_recipe(user, title="Soup", carbohydrates=20)
    client.force_login(user)
    detail = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
    assert "g fiber" not in detail


def test_detail_with_only_fiber_shows_the_facts(client, user):
    recipe = create_recipe(user, title="Soup", fiber=5)
    client.force_login(user)
    detail = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
    assert "5 g fiber" in detail


def test_recipe_editor_rejects_negative_fiber(client, user):
    """Too large values are rejected by PostgreSQL's integer range, which the SQLite test database lacks."""
    recipe = create_recipe(user, title="Soup", fiber=3, ingredients=[{"name": "Lentils"}], steps=["Cook"])
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-update", args=[recipe.pk]), editor_data(recipe, fiber="-1"))

    assert response.status_code == 422
    recipe.refresh_from_db()
    assert recipe.fiber == 3


def test_recipe_pdf_contains_fiber(client, user):
    recipe = create_recipe(user, title="Soup", carbohydrates=55, fiber=8, steps=["Cook"])
    client.force_login(user)

    text = pdf_text(client.get(reverse("mampio:recipe-pdf", args=[recipe.pk])).content)
    with browser_language(client, "de"):
        german = pdf_text(client.get(reverse("mampio:recipe-pdf", args=[recipe.pk])).content)

    assert text.index("55 g carbohydrates") < text.index("8 g fiber")
    assert "8 g Ballaststoffe" in german


def test_api_creates_updates_reads_and_clears_fiber(client, user):
    headers = api_headers(user)
    created = client.post(reverse("recipe-list"), json.dumps({"title": "Soup", "fiber": 8}),
                          content_type="application/json", **headers)
    assert created.status_code == 201
    assert created.json()["fiber"] == 8
    url = reverse("recipe-detail", args=[created.json()["id"]])

    updated = client.patch(url, json.dumps({"fiber": 11}), content_type="application/json", **headers)
    assert updated.status_code == 200
    assert client.get(url, **headers).json()["fiber"] == 11

    cleared = client.patch(url, json.dumps({"fiber": None}), content_type="application/json", **headers)
    assert cleared.json()["fiber"] is None
    assert Recipe.objects.get(pk=created.json()["id"]).fiber is None


@pytest.mark.parametrize("value", INVALID_FIBER)
def test_api_rejects_invalid_fiber(client, user, value):
    response = client.post(reverse("recipe-list"), json.dumps({"title": "Soup", "fiber": value}),
                           content_type="application/json", **api_headers(user))
    assert response.status_code == 400
    assert "fiber" in response.json()
    assert not Recipe.objects.filter(user=user).exists()


def test_openapi_schema_documents_fiber(client):
    schema = client.get(reverse("api-schema"), HTTP_ACCEPT="application/json").json()
    fiber = schema["components"]["schemas"]["Recipe"]["properties"]["fiber"]
    assert fiber["minimum"] == 0
    assert fiber["maximum"] == COUNT_LIMIT


def test_mcp_creates_updates_and_gets_fiber(user):
    ctx = authorization_context(Token.objects.create(user=user))

    created = server.create_recipe(title="Soup", ctx=ctx, carbohydrates=55, fiber=8)
    assert created["fiber"] == 8
    updated = server.update_recipe(ctx, recipe_id=created["id"], changes={"fiber": 12})
    assert updated["fiber"] == 12
    assert updated["carbohydrates"] == 55
    assert server.get_recipe(created["id"], ctx)["fiber"] == 12
    assert Recipe.objects.get(pk=created["id"]).fiber == 12


@pytest.mark.parametrize("value", INVALID_FIBER)
def test_mcp_rejects_invalid_fiber(user, value):
    ctx = authorization_context(Token.objects.create(user=user))
    recipe = create_recipe(user, title="Soup", fiber=3)

    with pytest.raises(ToolError):
        server.create_recipe(title="Stew", ctx=ctx, fiber=value)
    with pytest.raises(ToolError):
        server.update_recipe(ctx, recipe_id=recipe.pk, changes={"fiber": value})

    recipe.refresh_from_db()
    assert recipe.fiber == 3
    assert Recipe.objects.filter(user=user).count() == 1


def test_mcp_tools_describe_fiber():
    tools = {tool.name: tool for tool in server.mcp._tool_manager.list_tools()}
    assert "fiber" in tools["create_recipe"].parameters["properties"]
    assert "fiber" in tools["create_recipe"].description
    update_schema = json.dumps(tools["update_recipe"].parameters)
    assert '"fiber"' in update_schema


def test_export_and_import_round_trip_fiber(client, user):
    recipe = create_recipe(user, title="Soup", fiber=8, ingredients=[{"name": "Lentils"}], steps=["Cook"])
    client.force_login(user)

    exported = client.post(reverse("mampio:export-json"), {"recipes": [recipe.pk]}).content.decode()
    assert json.loads(exported)["recipes"][0]["fiber"] == 8
    response = client.post(reverse("mampio:import-json"), {"json_data": exported})

    assert response.status_code == 302
    assert Recipe.objects.filter(user=user).exclude(pk=recipe.pk).get().fiber == 8


def test_import_of_an_old_export_without_fiber_still_works(client, user):
    client.force_login(user)
    old_export = {"recipes": [{"title": "Soup", "carbohydrates": 55, "ingredients": [], "steps": []}]}

    response = client.post(reverse("mampio:import-json"), {"json_data": json.dumps(old_export)})

    assert response.status_code == 302
    recipe = Recipe.objects.get(user=user, title="Soup")
    assert recipe.carbohydrates == 55
    assert recipe.fiber is None


@pytest.mark.parametrize("value", INVALID_FIBER)
def test_import_rejects_invalid_fiber(client, user, value):
    client.force_login(user)
    payload = {"recipes": [{"title": "Soup", "fiber": value}]}

    client.post(reverse("mampio:import-json"), {"json_data": json.dumps(payload)})

    assert not Recipe.objects.filter(user=user).exists()
