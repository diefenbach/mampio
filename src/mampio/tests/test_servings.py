"""Servings on recipes: stored through every interface, scaled on the recipe page and on the shopping list."""

import json

import pytest
from django.urls import reverse
from mcp.server.mcpserver.exceptions import ToolError
from rest_framework.authtoken.models import Token

from mampio.errors import ServiceError
from mampio.mcp_server import add_recipe_to_list as mcp_add_recipe_to_list
from mampio.mcp_server import create_recipe as mcp_create_recipe
from mampio.mcp_server import mcp
from mampio.mcp_server import update_recipe as mcp_update_recipe
from mampio.mcp_server import RecipeUpdateInput
from mampio.models import Recipe
from mampio.services import create_recipe, create_shopping_list, recipe_export_data
from mampio.tests.test_mcp import authorization_context


def _curry(user, servings=2):
    return create_recipe(
        user,
        title="Curry",
        servings=servings,
        ingredients=[
            {"name": "Tofu", "quantity": "200 g"},
            {"name": "Salz", "quantity": "½ TL"},
            {"name": "Koriander", "quantity": "Nach Geschmack"},
        ],
    )


def _quantities(shopping_list):
    return {item.name: item.quantity for item in shopping_list.items.all()}


# Storing servings


@pytest.mark.django_db
def test_recipe_form_saves_servings(client, user):
    client.force_login(user)
    response = client.post(reverse("mampio:recipe-create"), {"title": "Curry", "servings": "4"})
    assert response.status_code == 302
    assert Recipe.objects.get(user=user, title="Curry").servings == 4


@pytest.mark.django_db
@pytest.mark.parametrize("servings", ["0", "-1", "1.5", "101"])
def test_recipe_form_rejects_invalid_servings(client, user, servings):
    client.force_login(user)
    response = client.post(reverse("mampio:recipe-create"), {"title": "Curry", "servings": servings})
    assert response.status_code in (200, 422)
    assert not Recipe.objects.filter(user=user).exists()


@pytest.mark.django_db
@pytest.mark.parametrize("servings", [0, -1, 101, 1.5, True])
def test_service_rejects_invalid_servings(user, servings):
    with pytest.raises(ServiceError):
        create_recipe(user, title="Curry", servings=servings)


@pytest.mark.django_db
def test_api_creates_and_updates_servings(client, user):
    headers = {"HTTP_AUTHORIZATION": f"Bearer {Token.objects.create(user=user).key}"}
    created = client.post(reverse("recipe-list"), json.dumps({"title": "Curry", "servings": 2}),
                          content_type="application/json", **headers)
    assert created.status_code == 201
    assert created.json()["servings"] == 2

    url = reverse("recipe-detail", args=[created.json()["id"]])
    changed = client.patch(url, json.dumps({"servings": 4}), content_type="application/json", **headers)
    assert changed.json()["servings"] == 4
    rejected = client.patch(url, json.dumps({"servings": 0}), content_type="application/json", **headers)
    assert rejected.status_code == 400
    assert Recipe.objects.get(pk=created.json()["id"]).servings == 4


@pytest.mark.django_db
def test_mcp_creates_and_updates_servings(user):
    ctx = authorization_context(Token.objects.create(user=user))
    created = mcp_create_recipe(title="Curry", servings=2, ctx=ctx)
    assert created["servings"] == 2

    changed = mcp_update_recipe(ctx=ctx, recipe_id=created["id"], changes=RecipeUpdateInput(servings=4))
    assert changed["servings"] == 4
    cleared = mcp_update_recipe(ctx=ctx, recipe_id=created["id"], changes=RecipeUpdateInput(servings=None))
    assert cleared["servings"] is None


def test_mcp_recipe_tools_accept_servings():
    tools = {tool.name: tool for tool in mcp._tool_manager.list_tools()}
    assert "servings" in tools["create_recipe"].parameters["properties"]
    assert "servings" in tools["add_recipe_to_list"].parameters["properties"]


@pytest.mark.django_db
def test_json_export_and_import_keep_servings(client, user):
    exported = recipe_export_data(_curry(user, servings=3))
    assert exported["servings"] == 3

    client.force_login(user)
    exported["title"] = "Imported curry"
    response = client.post(reverse("mampio:import-json"), {"json_data": json.dumps({"recipes": [exported]})})
    assert response.status_code == 302
    assert Recipe.objects.get(user=user, title="Imported curry").servings == 3


# Scaling on the recipe page


@pytest.mark.django_db
def test_detail_shows_the_recipe_quantities_and_its_servings(client, user):
    recipe = _curry(user)
    client.force_login(user)
    content = client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()
    assert 'data-servings="2"' in content
    assert "200 g" in content and "½ TL" in content


@pytest.mark.django_db
def test_detail_scales_quantities_to_the_chosen_servings(client, user):
    recipe = _curry(user)
    client.force_login(user)
    content = client.get(reverse("mampio:recipe-detail", args=[recipe.pk]), {"servings": 4}).content.decode()
    assert 'data-servings="4"' in content
    assert "400 g" in content and "1 TL" in content and "Nach Geschmack" in content
    assert "200 g" not in content
    assert '?servings=3"' in content and '?servings=5"' in content
    assert 'name="servings" value="4"' in content
    recipe.refresh_from_db()
    assert recipe.ingredients.get(name="Tofu").quantity == "200 g"


@pytest.mark.django_db
@pytest.mark.parametrize("servings", ["0", "abc", "101", "-2"])
def test_detail_ignores_invalid_servings(client, user, servings):
    recipe = _curry(user)
    client.force_login(user)
    content = client.get(reverse("mampio:recipe-detail", args=[recipe.pk]), {"servings": servings}).content.decode()
    assert 'data-servings="2"' in content
    assert "200 g" in content


@pytest.mark.django_db
def test_detail_has_no_servings_control_without_servings(client, user):
    recipe = _curry(user, servings=None)
    client.force_login(user)
    content = client.get(reverse("mampio:recipe-detail", args=[recipe.pk]), {"servings": 4}).content.decode()
    assert "data-servings" not in content
    assert "200 g" in content


# Scaling on the shopping list


@pytest.mark.django_db
def test_adding_a_recipe_to_a_list_from_the_page_uses_the_chosen_servings(client, user):
    recipe = _curry(user)
    client.force_login(user)
    response = client.post(reverse("mampio:recipe-add-to-list", args=[recipe.pk]), {"title": "Einkauf", "servings": "6"})
    assert response.status_code == 302
    shopping_list = user.shopping_lists.get(title="Einkauf")
    assert _quantities(shopping_list) == {"Tofu": "600 g", "Salz": "1 ½ TL", "Koriander": "Nach Geschmack"}


@pytest.mark.django_db
def test_adding_without_servings_copies_the_recipe_quantities(client, user):
    recipe = _curry(user)
    client.force_login(user)
    client.post(reverse("mampio:recipe-add-to-list", args=[recipe.pk]), {"title": "Einkauf"})
    assert _quantities(user.shopping_lists.get(title="Einkauf"))["Tofu"] == "200 g"


@pytest.mark.django_db
def test_api_adds_a_recipe_for_other_servings(client, user):
    recipe = _curry(user)
    shopping_list = create_shopping_list(user, title="Einkauf", date="2026-11-29")
    headers = {"HTTP_AUTHORIZATION": f"Bearer {Token.objects.create(user=user).key}"}
    response = client.post(reverse("recipe-add-to-list", args=[recipe.pk]),
                           json.dumps({"list_id": shopping_list.pk, "servings": 1}),
                           content_type="application/json", **headers)
    assert response.status_code == 200
    assert _quantities(shopping_list) == {"Tofu": "100 g", "Salz": "¼ TL", "Koriander": "Nach Geschmack"}


@pytest.mark.django_db
def test_mcp_adds_a_recipe_for_other_servings(user):
    recipe = _curry(user)
    ctx = authorization_context(Token.objects.create(user=user))
    result = mcp_add_recipe_to_list(ctx=ctx, recipe_id=recipe.pk, list_title="Einkauf", servings=4)
    assert {item["name"]: item["quantity"] for item in result["items"]}["Tofu"] == "400 g"


@pytest.mark.django_db
def test_servings_for_a_recipe_without_servings_are_refused(user):
    recipe = _curry(user, servings=None)
    ctx = authorization_context(Token.objects.create(user=user))
    with pytest.raises(ToolError):
        mcp_add_recipe_to_list(ctx=ctx, recipe_id=recipe.pk, list_title="Einkauf", servings=4)
    assert not user.shopping_lists.filter(title="Einkauf").exists()


@pytest.mark.django_db
def test_htmx_servings_change_returns_only_the_ingredients_and_the_list_servings(client, user):
    recipe = _curry(user)
    client.force_login(user)
    response = client.get(
        reverse("mampio:recipe-detail", args=[recipe.pk]),
        {"servings": 4},
        HTTP_HX_REQUEST="true",
        HTTP_HX_TARGET="ingredients-section",
    )
    content = response.content.decode()
    assert response.status_code == 200
    assert content.lstrip().startswith('<section id="ingredients-section"')
    assert "400 g" in content
    assert '<input type="hidden" name="servings" value="4" id="id_servings" hx-swap-oob="true">' in content
    assert "<html" not in content and "recipe-actions" not in content
