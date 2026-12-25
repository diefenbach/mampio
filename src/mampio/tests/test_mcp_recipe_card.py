"""The recipe card (MCP Apps) and the results it is drawn from, read over HTTP as a client does."""

import base64
import io
import json
import re
from html.parser import HTMLParser

import pytest
from PIL import Image

from mampio.models import Recipe
from mampio.presenters import recipe_data
from mampio.services import create_recipe, set_owned_recipe_image
from mampio.tests.mcp_client import rpc as rpc

pytestmark = pytest.mark.django_db(transaction=True)

CARD_URI = "ui://mampio/recipe-card.html"
CARD_MIME_TYPE = "text/html;profile=mcp-app"
# Claude takes tool results above about 150,000 characters out of the chat; the card would stay empty.
RESULT_BUDGET = 100_000


def busy_jpeg() -> bytes:
    """A photo-sized picture with as much detail as a busy food photo."""
    noise = Image.effect_noise((200, 150), 57).resize((1600, 1200), Image.Resampling.BICUBIC).convert("RGB")
    output = io.BytesIO()
    noise.save(output, format="JPEG", quality=95)
    return output.getvalue()


def soup(user) -> Recipe:
    """A recipe without a picture."""
    return create_recipe(user, title="Soup", ingredients=[{"name": "Lentils", "quantity": "200 g"}], steps=["Simmer"])


def test_only_the_tools_that_show_one_recipe_point_to_the_card(rpc):
    tools = rpc("tools/list")["tools"]

    linked = {tool["name"]: tool["_meta"]["ui"]["resourceUri"] for tool in tools if "ui" in tool.get("_meta", {})}
    assert linked == {"get_recipe": CARD_URI, "generate_recipe_image": CARD_URI}


def test_a_host_finds_and_reads_the_card_with_its_content_policy(rpc):
    [listed] = [entry for entry in rpc("resources/list")["resources"] if entry["uri"] == CARD_URI]
    [card] = rpc("resources/read", {"uri": CARD_URI})["contents"]

    assert listed["mimeType"] == card["mimeType"] == CARD_MIME_TYPE
    assert card["_meta"]["ui"]["csp"] == {"resourceDomains": ["https://app.mampio.com"]}
    assert card["text"].startswith("<!DOCTYPE html>")


def test_the_card_is_the_same_for_everyone_and_loads_nothing(rpc, user):
    soup(user)

    html = rpc("resources/read", {"uri": CARD_URI})["contents"][0]["text"]

    assert "Soup" not in html and user.email not in html
    assert set(re.findall(r"(?:https?|wss?):?//[^/\"'`\s)]+", html)) == {"https://app.mampio.com"}
    loading: list[tuple[str, str]] = []

    class Loads(HTMLParser):
        def handle_starttag(self, tag, attrs):
            loading.extend((tag, name) for name, _ in attrs if name in {"src", "srcset", "href", "action", "data"})

    Loads().feed(html)
    assert loading == []
    assert not re.search(r"@import|url\(|\bfetch\(|XMLHttpRequest|WebSocket|sendBeacon|\bimport\b", html)


@pytest.mark.parametrize("with_picture", [False, True])
def test_a_client_without_apps_support_gets_the_plain_result(rpc, user, with_picture):
    recipe = soup(user)
    if with_picture:
        recipe = set_owned_recipe_image(user, recipe_id=recipe.pk, data=busy_jpeg())

    result = rpc("tools/call", {"name": "get_recipe", "arguments": {"recipe_id": recipe.pk}})

    # No structuredContent and no _meta: some clients would show the model those instead of the text.
    assert set(result) == {"content", "isError"}
    assert [block["type"] for block in result["content"]] == (["text", "image"] if with_picture else ["text"])
    assert json.loads(result["content"][0]["text"]) == recipe_data(recipe)


def test_the_result_with_a_detailed_picture_stays_in_the_chat(rpc, user):
    recipe = set_owned_recipe_image(user, recipe_id=soup(user).pk, data=busy_jpeg())

    result = rpc("tools/call", {"name": "get_recipe", "arguments": {"recipe_id": recipe.pk}})

    with Image.open(io.BytesIO(base64.b64decode(result["content"][1]["data"]))) as picture:
        assert max(picture.size) == 600
    assert len(json.dumps(result)) < RESULT_BUDGET
    with recipe.image.open("rb") as stored, Image.open(stored) as original:
        assert max(original.size) == 1600
