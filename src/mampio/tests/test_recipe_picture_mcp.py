"""get_recipe hands the recipe picture to the assistant as an image, next to the recipe's data."""

import base64
import io
import json
import logging

import pytest
from asgiref.sync import async_to_sync
from mcp.types import CallToolResult, ImageContent, TextContent
from PIL import Image
from rest_framework.authtoken.models import Token

from mampio import mcp_server as server
from mampio.models import Recipe
from mampio.services import create_recipe, set_owned_recipe_image
from mampio.tests.gemini import png
from mampio.tests.test_mcp import authorization_context

pytestmark = pytest.mark.django_db(transaction=True)


def get_recipe(user, recipe: Recipe) -> CallToolResult:
    """Call get_recipe as `user` and return the result a client receives."""
    ctx = authorization_context(Token.objects.get_or_create(user=user)[0])
    call = async_to_sync(server.mcp._tool_manager.call_tool)
    return call("get_recipe", {"recipe_id": recipe.pk}, ctx, convert_result=True)


def recipe_json(result: CallToolResult) -> dict:
    """The recipe's data, always the first block."""
    text = result.content[0]
    assert isinstance(text, TextContent)
    return json.loads(text.text)


def test_the_picture_follows_the_data_scaled_down_for_a_chat(user):
    recipe = create_recipe(user, title="Soup")
    recipe = set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((2000, 1500)))

    result = get_recipe(user, recipe)

    assert recipe_json(result)["picture_url"] == recipe.image.url
    [picture] = result.content[1:]
    assert isinstance(picture, ImageContent)
    assert picture.mime_type == "image/webp"
    with Image.open(io.BytesIO(base64.b64decode(picture.data))) as image:
        assert (image.format, image.size) == ("WEBP", (800, 600))


def test_without_a_picture_only_the_data_is_returned(user):
    result = get_recipe(user, create_recipe(user, title="Soup"))

    assert recipe_json(result)["title"] == "Soup"
    assert len(result.content) == 1


@pytest.mark.parametrize("damage", ["missing", "not an image"])
def test_an_unreadable_picture_is_logged_and_the_data_still_returned(user, caplog, damage):
    recipe = create_recipe(user, title="Soup")
    recipe = set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((20, 20)))
    storage, name = recipe.image.storage, recipe.image.name
    if damage == "missing":
        storage.delete(name)
    else:
        with storage.open(name, "wb") as file:
            file.write(b"broken")

    with caplog.at_level(logging.ERROR, logger="mampio.mcp_server"):
        result = get_recipe(user, recipe)

    assert not result.is_error
    assert recipe_json(result)["title"] == "Soup"
    assert len(result.content) == 1
    [record] = caplog.records
    assert str(recipe.pk) in record.getMessage() and record.exc_info
