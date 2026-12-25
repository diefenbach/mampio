"""A recipe image can be uploaded as a file through the REST API and as base64 through MCP.

Both run the shared service: the image is re-encoded as WebP (at most 1600 px), too large or
non-image data is refused with a clear message, the replaced file is deleted after the commit, and
another user's recipe behaves as missing. Real transactions, because file deletions run on commit.
"""

import base64
import io
import json

import pytest
from asgiref.sync import async_to_sync
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.urls import reverse
from mcp.server.mcpserver.exceptions import ToolError
from PIL import Image
from rest_framework.test import APIClient

from mampio import mcp_server as server
from mampio.models import Recipe
from mampio.services import create_recipe
from mampio.tests.language import browser_language
from mampio.tests.mcp_client import mcp_http_client, post_rpc
from mampio.tests.test_mcp import authorization_context
from mampio.tests.tokens import token_for

pytestmark = pytest.mark.django_db(transaction=True)

TOO_LARGE = 5 * 1024 * 1024 + 1


def picture(size: tuple[int, int] = (64, 48), image_format: str = "PNG") -> bytes:
    """Return an encoded image of the given size and format."""
    buffer = io.BytesIO()
    Image.new("RGB", size, "orange").save(buffer, image_format)
    return buffer.getvalue()


def stored_image(recipe: Recipe) -> Image.Image:
    """Open the recipe's stored image file."""
    recipe.refresh_from_db()
    with default_storage.open(recipe.image.name) as file:
        image = Image.open(io.BytesIO(file.read()))
        image.load()
        return image


@pytest.fixture
def api(user):
    """An API client authenticated as `user` with a Bearer token."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token_for(user).key}")
    return client


def put_image(client: APIClient, recipe_id: int, data: bytes, name: str = "photo.png"):
    """Upload `data` as the recipe image through the API."""
    return client.put(reverse("recipe-image", args=[recipe_id]),
                      {"image": SimpleUploadedFile(name, data)}, format="multipart")


def call_tool(user, tool: str, arguments: dict):
    """Call an MCP tool as `user`."""
    ctx = authorization_context(token_for(user))
    return async_to_sync(server.mcp._tool_manager.call_tool)(tool, arguments, ctx)


def tool_error(user, tool: str, arguments: dict) -> dict:
    """Call an MCP tool that must fail and return its JSON error."""
    with pytest.raises(ToolError) as error:
        call_tool(user, tool, arguments)
    return json.loads(str(error.value).split(": ", 1)[1])  # after "Error executing tool <name>: "


# REST API


def test_the_api_stores_an_upload_as_webp_scaled_down_and_keeps_the_image_url(api, user):
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")

    response = put_image(api, recipe.pk, picture((3200, 1600), "JPEG"), "photo.jpg")

    assert response.status_code == 200, response.content
    recipe.refresh_from_db()
    assert response.json()["picture_url"].endswith(recipe.image.url)
    assert recipe.image.name.endswith(".webp")
    image = stored_image(recipe)
    assert image.format == "WEBP"
    assert image.size == (1600, 800)
    assert recipe.image_url == "https://example.com/soup.jpg"


def test_the_api_replaces_an_image_and_deletes_the_old_file(api, user):
    recipe = create_recipe(user, title="Soup")
    put_image(api, recipe.pk, picture())
    recipe.refresh_from_db()
    old = recipe.image.name

    response = put_image(api, recipe.pk, picture((10, 10), "GIF"), "new.gif")

    assert response.status_code == 200, response.content
    recipe.refresh_from_db()
    assert recipe.image.name != old
    assert default_storage.exists(recipe.image.name)
    assert not default_storage.exists(old)


def test_the_api_deletes_the_image_and_its_file(api, user):
    recipe = create_recipe(user, title="Soup")
    put_image(api, recipe.pk, picture())
    recipe.refresh_from_db()
    old = recipe.image.name

    response = api.delete(reverse("recipe-image", args=[recipe.pk]))

    assert response.status_code == 200, response.content
    assert response.json()["picture_url"] == ""
    recipe.refresh_from_db()
    assert not recipe.image
    assert not default_storage.exists(old)


@pytest.mark.parametrize("method", ["put", "delete"])
def test_the_api_treats_another_users_recipe_as_missing(api, user, other_user, method):
    foreign = create_recipe(other_user, title="Private")
    put_image(APIClient(headers={"Authorization": f"Bearer {token_for(other_user).key}"}),
              foreign.pk, picture())
    foreign.refresh_from_db()
    stored = foreign.image.name

    if method == "put":
        response = put_image(api, foreign.pk, picture())
    else:
        response = api.delete(reverse("recipe-image", args=[foreign.pk]))

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    foreign.refresh_from_db()
    assert foreign.image.name == stored
    assert default_storage.exists(stored)


@pytest.mark.parametrize(("data", "message"), [
    (b"%PDF-1.4 not a picture", "The file is not a supported image (JPEG, PNG, WebP or GIF)."),
    (b"\0" * TOO_LARGE, "The image is too large."),
])
def test_the_api_refuses_non_images_and_too_large_files_and_keeps_the_old_image(api, user, data, message):
    recipe = create_recipe(user, title="Soup")
    put_image(api, recipe.pk, picture())
    recipe.refresh_from_db()
    old = recipe.image.name

    response = put_image(api, recipe.pk, data, "photo.png")

    assert response.status_code == 400
    assert response.json() == {"code": "invalid_input", "detail": message, "image": message}
    recipe.refresh_from_db()
    assert recipe.image.name == old
    assert default_storage.exists(old)


def test_the_api_answers_a_non_image_in_german(client, user):
    recipe = create_recipe(user, title="Suppe")
    token = token_for(user)

    with browser_language(client, "de"):
        response = client.put(
            reverse("recipe-image", args=[recipe.pk]),
            encode_multipart(BOUNDARY, {"image": SimpleUploadedFile("a.png", b"no picture")}),
            content_type=MULTIPART_CONTENT, HTTP_AUTHORIZATION=f"Bearer {token.key}",
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "Die Datei ist kein unterstütztes Bild (JPEG, PNG, WebP oder GIF)."


def test_the_api_requires_the_image_field(api, user):
    recipe = create_recipe(user, title="Soup")

    response = api.put(reverse("recipe-image", args=[recipe.pk]), {}, format="multipart")

    assert response.status_code == 400
    assert "image" in response.json()


@pytest.mark.parametrize("method", ["put", "delete"])
def test_the_api_requires_authentication(user, method):
    recipe = create_recipe(user, title="Soup")

    if method == "put":
        response = put_image(APIClient(), recipe.pk, picture())
    else:
        response = APIClient().delete(reverse("recipe-image", args=[recipe.pk]))

    assert response.status_code == 401
    recipe.refresh_from_db()
    assert not recipe.image


def test_the_openapi_schema_documents_the_image_upload(api):
    schema = APIClient().get(reverse("api-schema"), {"format": "json"}).json()

    operations = schema["paths"]["/api/v1/recipes/{id}/image/"]
    upload = operations["put"]["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert upload["properties"]["image"]["format"] == "binary"
    assert upload["required"] == ["image"]
    assert "delete" in operations


# MCP


def test_mcp_sets_the_image_from_base64(user):
    recipe = create_recipe(user, title="Soup")

    result = call_tool(user, "set_recipe_image", {
        "recipe_id": recipe.pk, "image_base64": base64.b64encode(picture((2000, 100))).decode(),
    })

    recipe.refresh_from_db()
    assert result["id"] == recipe.pk
    assert result["picture_url"] == recipe.image.url
    image = stored_image(recipe)
    assert image.format == "WEBP"
    assert image.size == (1600, 80)


def test_mcp_replaces_and_clears_the_image_and_deletes_the_files(user):
    recipe = create_recipe(user, title="Soup")
    call_tool(user, "set_recipe_image", {"recipe_id": recipe.pk, "image_base64": base64.b64encode(picture()).decode()})
    recipe.refresh_from_db()
    first = recipe.image.name

    call_tool(user, "set_recipe_image", {"recipe_id": recipe.pk, "image_base64": base64.b64encode(picture()).decode()})
    recipe.refresh_from_db()
    second = recipe.image.name
    result = call_tool(user, "clear_recipe_image", {"recipe_id": recipe.pk})

    assert second != first
    assert not default_storage.exists(first)
    assert not default_storage.exists(second)
    assert result["picture_url"] == ""
    recipe.refresh_from_db()
    assert not recipe.image


@pytest.mark.parametrize("value", ["not base64!", "aGVsbG8", "data:image/png;base64,iVBORw0KGgo="])
def test_mcp_refuses_invalid_base64(user, value):
    recipe = create_recipe(user, title="Soup")

    error = tool_error(user, "set_recipe_image", {"recipe_id": recipe.pk, "image_base64": value})

    assert error == {"code": "invalid_input", "message": "image_base64 is not valid base64.", "field": "image_base64"}
    recipe.refresh_from_db()
    assert not recipe.image


@pytest.mark.parametrize(("data", "message"), [
    (b"plain text, not a picture", "The file is not a supported image (JPEG, PNG, WebP or GIF)."),
    (b"\0" * TOO_LARGE, "The image is too large."),
])
def test_mcp_refuses_non_images_and_too_large_data(user, data, message):
    recipe = create_recipe(user, title="Soup")

    error = tool_error(user, "set_recipe_image", {"recipe_id": recipe.pk, "image_base64": base64.b64encode(data).decode()})

    assert error == {"code": "invalid_input", "message": message, "field": "image"}
    recipe.refresh_from_db()
    assert not recipe.image


@pytest.mark.parametrize("tool", ["set_recipe_image", "clear_recipe_image"])
def test_mcp_treats_another_users_recipe_as_missing(user, other_user, tool):
    foreign = create_recipe(other_user, title="Private")
    call_tool(other_user, "set_recipe_image",
              {"recipe_id": foreign.pk, "image_base64": base64.b64encode(picture()).decode()})
    foreign.refresh_from_db()
    stored = foreign.image.name
    arguments = {"recipe_id": foreign.pk}
    if tool == "set_recipe_image":
        arguments["image_base64"] = base64.b64encode(picture()).decode()

    error = tool_error(user, tool, arguments)

    assert error["code"] == "not_found"
    foreign.refresh_from_db()
    assert foreign.image.name == stored
    assert default_storage.exists(stored)


@pytest.mark.parametrize("size, status", [(TOO_LARGE - 1, 200), (2 * TOO_LARGE, 413)], ids=["5 MB", "10 MB"])
def test_the_mcp_server_accepts_a_request_with_a_picture_of_5_mb_but_not_any_size(user, size, status):
    """Base64 makes the picture a third larger, and the MCP library's own limit is 4 MiB per request."""
    recipe = create_recipe(user, title="Soup")
    data = picture().ljust(size, b"\0")
    arguments = {"recipe_id": recipe.pk, "image_base64": base64.b64encode(data).decode()}

    with mcp_http_client() as client:
        response = post_rpc(client, "tools/call", {"name": "set_recipe_image", "arguments": arguments},
                            authorization=f"Bearer {token_for(user).key}")

    recipe.refresh_from_db()
    assert response.status_code == status
    assert bool(recipe.image) is (status == 200)
