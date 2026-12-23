"""Generating a recipe picture from the web UI and MCP: storage, the AI mark, daily limits, and failures.

The fixture `gemini` (mampio.tests.gemini) plays Google's endpoint, so the real request code runs.
"""

import http.client
import json
import logging
import urllib.request
from datetime import UTC, datetime, timedelta

import pytest
from asgiref.sync import async_to_sync
from django.contrib.messages import get_messages
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ImageContent, TextContent
from PIL import Image
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from mampio import mcp_server as server
from mampio.models import GeneratedPicture, Recipe
from mampio.services import (
    ObjectNotFoundError, ServiceError, clear_owned_recipe_image, create_recipe, generate_recipe_image,
    set_owned_recipe_image, update_owned_recipe,
)
from mampio.tests.conftest import verified_user
from mampio.tests.gemini import error_answer, png
from mampio.tests.language import browser_language
from mampio.tests.test_mcp import authorization_context
from mampio.tests.test_recipe_editor import editor_data

pytestmark = pytest.mark.django_db(transaction=True)

LIMIT_REACHED = "Daily limit for generated pictures reached, try again tomorrow."
NOT_ENABLED = "Generating pictures is not enabled for your account."
TOTAL_LIMIT_REACHED = "No more pictures can be generated today, try again tomorrow."
FAILED = "The picture could not be generated. Please try again later."


@pytest.fixture
def recipe(user) -> Recipe:
    """A recipe without a picture."""
    return create_recipe(user, title="Lentil soup", description="From grandma",
                         ingredients=[{"name": "Red lentils", "quantity": "200 g"}])


def call_tool(user, recipe: Recipe):
    """Call generate_recipe_image through MCP as `user` and return the result a client receives."""
    ctx = authorization_context(Token.objects.get_or_create(user=user)[0])
    call = async_to_sync(server.mcp._tool_manager.call_tool)
    return call("generate_recipe_image", {"recipe_id": recipe.pk}, ctx, convert_result=True)


def generate_url(recipe: Recipe) -> str:
    return reverse("mampio:recipe-generate-picture", args=[recipe.pk])


def set_daily_limit(user, limit: int) -> None:
    """Store the user's daily limit, as the operator does in the Django admin."""
    user.generated_pictures_per_day = limit
    user.save(update_fields=["generated_pictures_per_day"])


def detail(client, recipe: Recipe) -> str:
    """The HTML of the recipe's page."""
    return client.get(reverse("mampio:recipe-detail", args=[recipe.pk])).content.decode()


def test_the_generated_picture_is_stored_as_webp_and_marked(gemini, user, recipe):
    generate_recipe_image(user, recipe.pk)

    recipe.refresh_from_db()
    assert recipe.image_ai_generated is True
    with default_storage.open(recipe.image.name) as stored, Image.open(stored) as image:
        assert (image.format, max(image.size)) == ("WEBP", 1600)


def test_only_the_title_and_ingredient_names_are_sent(gemini, user, recipe):
    generate_recipe_image(user, recipe.pk)

    [prompt] = gemini.prompts()
    assert "Lentil soup" in prompt and "Red lentils" in prompt
    assert "200 g" not in prompt and "grandma" not in prompt and user.email not in prompt


def test_generating_again_replaces_the_generated_picture_and_its_file(gemini, user, recipe):
    first = generate_recipe_image(user, recipe.pk).image.name

    second = generate_recipe_image(user, recipe.pk).image.name

    assert second != first
    assert default_storage.exists(second) and not default_storage.exists(first)


def test_the_users_own_picture_is_never_replaced(gemini, user, recipe):
    own = set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((20, 20))).image.name

    with pytest.raises(ServiceError, match="already has its own picture"):
        generate_recipe_image(user, recipe.pk)

    recipe.refresh_from_db()
    assert recipe.image.name == own and default_storage.exists(own)
    assert gemini.requests == []


def test_a_picture_added_while_generating_wins(gemini, user, recipe, mocker):
    def upload_meanwhile(prompt: str) -> bytes:
        set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((20, 20)))
        return png()

    mocker.patch("mampio.services.generate_image", side_effect=upload_meanwhile)

    with pytest.raises(ServiceError, match="already has its own picture"):
        generate_recipe_image(user, recipe.pk)

    recipe.refresh_from_db()
    assert recipe.image_ai_generated is False
    with default_storage.open(recipe.image.name) as stored, Image.open(stored) as image:
        assert image.size == (20, 20)


def test_another_users_recipe_is_not_found_and_nothing_is_sent(gemini, other_user, client, recipe):
    with pytest.raises(ObjectNotFoundError):
        generate_recipe_image(other_user, recipe.pk)
    client.force_login(other_user)

    assert client.post(generate_url(recipe)).status_code == 404
    assert gemini.requests == []


def test_a_user_gets_three_pictures_a_day(gemini, user, other_user, recipe):
    for _ in range(3):
        generate_recipe_image(user, recipe.pk)
    kept = Recipe.objects.get(pk=recipe.pk).image.name

    with pytest.raises(ServiceError, match=LIMIT_REACHED):
        generate_recipe_image(user, recipe.pk)

    recipe.refresh_from_db()
    assert recipe.image.name == kept and default_storage.exists(kept)
    assert len(gemini.requests) == 3
    assert generate_recipe_image(other_user, create_recipe(other_user, title="Stew").pk).image


@pytest.mark.parametrize("entry", ["web", "mcp"])
@pytest.mark.parametrize(("limit", "refusal"), [(0, NOT_ENABLED), (5, LIMIT_REACHED)])
def test_the_users_own_limit_decides_how_many_pictures_are_generated(
    gemini, client, user, recipe, entry, limit, refusal
):
    set_daily_limit(user, limit)
    client.force_login(user)

    def generate() -> str:
        if entry == "web":
            return client.post(generate_url(recipe), headers={"HX-Request": "true"}).content.decode()
        try:
            return str(call_tool(user, recipe).content)
        except ToolError as error:
            return str(error)

    answers = [generate() for _ in range(limit + 1)]

    shown = f'role="alert">{refusal}' if entry == "web" else refusal  # not the hint beside the button
    assert [shown in answer for answer in answers] == [False] * limit + [True]
    assert len(gemini.requests) == limit


def test_a_high_user_limit_does_not_lift_the_total_limit(gemini, user, recipe):
    set_daily_limit(user, 60)
    GeneratedPicture.objects.bulk_create(GeneratedPicture(user=user) for _ in range(50))

    with pytest.raises(ServiceError, match=TOTAL_LIMIT_REACHED):
        generate_recipe_image(user, recipe.pk)

    assert gemini.requests == []


def test_the_limit_starts_again_at_midnight_in_berlin(gemini, user, recipe, mocker):
    midnight = datetime(2026, 7, 1, 22, tzinfo=UTC)  # 2 July, 00:00 in Berlin
    for _ in range(3):
        GeneratedPicture.objects.create(user=user, created_at=midnight - timedelta(minutes=1))

    mocker.patch("django.utils.timezone.now", return_value=midnight - timedelta(seconds=1))
    with pytest.raises(ServiceError, match=LIMIT_REACHED):
        generate_recipe_image(user, recipe.pk)
    mocker.patch("django.utils.timezone.now", return_value=midnight + timedelta(seconds=1))

    assert generate_recipe_image(user, recipe.pk).image


def test_all_users_together_get_fifty_pictures_a_day(gemini, user, recipe):
    others = [verified_user(f"user{number}@example.com") for number in range(17)]
    pictures = [GeneratedPicture(user=other) for other in others for _ in range(3)]
    GeneratedPicture.objects.bulk_create(pictures[:49])

    generate_recipe_image(user, recipe.pk)
    with pytest.raises(ServiceError, match=TOTAL_LIMIT_REACHED):
        generate_recipe_image(user, recipe.pk)

    assert len(gemini.requests) == 1


@pytest.mark.parametrize("failure", ["error", "blocked", "timeout", "dropped"])
def test_a_gemini_failure_is_logged_and_leaves_recipe_and_limit_unchanged(
    gemini, user, recipe, mocker, caplog, failure
):
    before = generate_recipe_image(user, recipe.pk)
    if failure == "error":
        gemini.answers = [error_answer(503, "The model is overloaded.")]
    elif failure == "blocked":
        gemini.answers = [(200, {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}})]
    else:
        error = TimeoutError("timed out") if failure == "timeout" else http.client.IncompleteRead(b"")
        mocker.patch("mampio.image_generation.urllib.request.urlopen", side_effect=error)

    with caplog.at_level(logging.ERROR, logger="mampio.services"), pytest.raises(ServiceError, match=FAILED):
        generate_recipe_image(user, recipe.pk)

    recipe.refresh_from_db()
    assert recipe.image.name == before.image.name and recipe.image_ai_generated
    assert GeneratedPicture.objects.filter(user=user).count() == 1
    [record] = caplog.records
    assert str(recipe.pk) in record.getMessage() and record.exc_info
    if failure == "blocked":
        assert "PROHIBITED_CONTENT" in caplog.text


def test_the_request_gives_up_before_gunicorn_kills_the_worker(gemini, user, recipe, mocker):
    """gunicorn stops a synchronous worker after 30 seconds; the user would see a bare 502."""
    urlopen = mocker.spy(urllib.request, "urlopen")

    generate_recipe_image(user, recipe.pk)

    assert urlopen.call_args.kwargs["timeout"] <= 25


# The AI mark goes away with the generated picture


def replace_by_mcp_upload(user, recipe, client):
    set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((20, 20)))


def replace_by_api_upload(user, recipe, client):
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {Token.objects.create(user=user).key}")
    answer = api.put(reverse("recipe-image", args=[recipe.pk]),
                     {"image": SimpleUploadedFile("own.png", png((20, 20)))}, format="multipart")
    assert answer.status_code == 200


def replace_by_image_url(user, recipe, client):
    update_owned_recipe(user, recipe_id=recipe.pk, changes={"image_url": "https://example.com/soup.jpg"})


def replace_in_the_editor(user, recipe, client):
    upload = SimpleUploadedFile("own.png", png((20, 20)), "image/png")
    save_editor(user, recipe, client, image=upload)


def clear_in_the_editor(user, recipe, client):
    save_editor(user, recipe, client, **{"image-clear": "on"})


def clear_by_service(user, recipe, client):
    clear_owned_recipe_image(user, recipe_id=recipe.pk)


def save_editor(user, recipe, client, **changes):
    client.force_login(user)
    recipe.refresh_from_db()
    answer = client.post(reverse("mampio:recipe-update", args=[recipe.pk]), editor_data(recipe, **changes))
    assert answer.status_code == 302


@pytest.mark.parametrize("change", [
    replace_by_mcp_upload, replace_by_api_upload, replace_by_image_url, replace_in_the_editor,
    clear_in_the_editor, clear_by_service,
])
def test_the_ai_mark_is_removed_with_the_generated_picture(gemini, image_server, user, recipe, client, change):
    generated = generate_recipe_image(user, recipe.pk).image.name

    change(user, recipe, client)

    recipe.refresh_from_db()
    assert recipe.image.name != generated
    assert recipe.image_ai_generated is False


def test_saving_the_editor_without_touching_the_picture_keeps_the_ai_mark(gemini, user, recipe, client):
    generate_recipe_image(user, recipe.pk)

    save_editor(user, recipe, client, title="Better soup")

    recipe.refresh_from_db()
    assert recipe.title == "Better soup"
    assert recipe.image_ai_generated is True


# MCP


def test_the_mcp_tool_returns_the_updated_recipe_and_the_picture(gemini, user, recipe):
    result = call_tool(user, recipe)

    recipe.refresh_from_db()
    text, picture = result.content
    assert isinstance(text, TextContent) and isinstance(picture, ImageContent)
    assert json.loads(text.text)["picture_url"] == recipe.image.url
    assert recipe.image_ai_generated is True


def test_the_mcp_tool_says_when_generation_is_not_set_up(user, recipe, settings):
    settings.GEMINI_API_KEY = ""

    with pytest.raises(ToolError, match="Generating pictures is not set up on this server."):
        call_tool(user, recipe)


# Web UI


def test_the_button_generates_the_picture_and_answers_the_marked_picture(gemini, client, user, recipe):
    client.force_login(user)
    page = detail(client, recipe)
    assert "Generate picture" in page and "AI-generated" not in page

    content = client.post(generate_url(recipe), headers={"HX-Request": "true"}).content.decode()

    recipe.refresh_from_db()
    assert "<html" not in content
    assert f'src="{recipe.image.url}"' in content
    assert "AI-generated" in content and "Generate again" in content
    assert "AI-generated" in client.get(reverse("mampio:recipes")).content.decode()


def button_and_hint(html: str) -> tuple[bool, str]:
    """Whether the button to generate a picture is disabled, and the hint beside it."""
    form = html.split('class="generate-picture"')[1].split("</form>")[0]
    hint = form.split('class="generate-picture-hint">')[1].split("</span>")[0]
    return " disabled" in form.split("<button")[1].split(">")[0], hint


def test_the_button_shows_how_many_pictures_are_left_today(gemini, client, user, recipe):
    client.force_login(user)
    seen = [button_and_hint(detail(client, recipe))]
    for _ in range(3):
        answer = client.post(generate_url(recipe), headers={"HX-Request": "true"}).content.decode()
        seen.append(button_and_hint(answer))

    limit = (True, "Daily limit reached, try again tomorrow")
    assert seen == [(False, "3 left today"), (False, "2 left today"), (False, "1 left today"), limit]
    assert button_and_hint(detail(client, recipe)) == limit


def test_the_button_follows_the_users_own_limit(gemini, client, user, recipe):
    client.force_login(user)
    GeneratedPicture.objects.create(user=user)

    set_daily_limit(user, 5)
    raised = button_and_hint(detail(client, recipe))
    set_daily_limit(user, 0)
    blocked = button_and_hint(detail(client, recipe))

    assert raised == (False, "4 left today")
    assert blocked == (True, NOT_ENABLED)
    with browser_language(client, "de"):
        german = button_and_hint(detail(client, recipe))
    assert german == (True, "Bilder erzeugen ist für dein Konto nicht freigeschaltet.")


def test_the_remaining_pictures_are_german_for_german_users(gemini, client, user, recipe):
    client.force_login(user)
    with browser_language(client, "de"):
        assert button_and_hint(detail(client, recipe)) == (False, "noch 3 heute")
        GeneratedPicture.objects.bulk_create(GeneratedPicture(user=user) for _ in range(3))
        assert button_and_hint(detail(client, recipe)) == (True, "Tageslimit erreicht, morgen geht's wieder")


@pytest.mark.parametrize("entry", ["web", "mcp"])
@pytest.mark.parametrize(("own", "others", "message"), [(3, 0, LIMIT_REACHED), (0, 50, TOTAL_LIMIT_REACHED)])
def test_the_message_tells_the_users_limit_from_the_total_limit(
    gemini, client, user, other_user, recipe, entry, own, others, message
):
    GeneratedPicture.objects.bulk_create(
        [GeneratedPicture(user=user) for _ in range(own)] + [GeneratedPicture(user=other_user) for _ in range(others)]
    )

    if entry == "web":
        client.force_login(user)
        shown = client.post(generate_url(recipe), headers={"HX-Request": "true"}).content.decode()
    else:
        with pytest.raises(ToolError) as error:
            call_tool(user, recipe)
        shown = str(error.value)

    assert message in shown
    assert gemini.requests == []


def test_the_button_works_without_javascript(gemini, client, user, recipe):
    client.force_login(user)

    response = client.post(generate_url(recipe))

    assert response.status_code == 302
    assert response["Location"] == reverse("mampio:recipe-detail", args=[recipe.pk])
    recipe.refresh_from_db()
    assert recipe.image_ai_generated is True


@pytest.mark.parametrize("htmx", [True, False])
def test_the_page_shows_why_generating_failed(gemini, client, user, recipe, htmx):
    gemini.answers = [error_answer(500, "Internal")]
    client.force_login(user)

    if htmx:
        shown = client.post(generate_url(recipe), headers={"HX-Request": "true"}).content.decode()
        assert "Generate picture" in shown  # to try again
    else:
        response = client.post(generate_url(recipe))
        shown = " ".join(str(message) for message in get_messages(response.wsgi_request))

    assert FAILED in shown


def test_the_button_is_hidden_without_a_key_and_for_the_users_own_picture(gemini, client, user, recipe, settings):
    client.force_login(user)
    url = generate_url(recipe)
    assert url in detail(client, recipe)

    settings.GEMINI_API_KEY = ""
    assert url not in detail(client, recipe)

    settings.GEMINI_API_KEY = "key"
    set_owned_recipe_image(user, recipe_id=recipe.pk, data=png((20, 20)))
    assert url not in detail(client, recipe)


def test_the_button_and_the_errors_are_german_for_german_users(gemini, client, user, recipe):
    gemini.answers = [error_answer(500, "Internal")]
    client.force_login(user)

    with browser_language(client, "de"):
        page = detail(client, recipe)
        failed = client.post(generate_url(recipe), headers={"HX-Request": "true"}).content.decode()

    assert "Bild erzeugen" in page
    assert "Das Bild konnte nicht erzeugt werden." in failed
