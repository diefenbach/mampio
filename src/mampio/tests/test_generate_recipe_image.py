"""generate_recipe_image asks Gemini for a recipe photo and stores it like an upload.

A local HTTP server plays Google's generateContent endpoint, so the real request code runs (URL,
key header, JSON body, error handling) without touching the network.
"""

import base64
import io
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import CommandError, call_command
from PIL import Image

from mampio import image_generation
from mampio.models import Recipe
from mampio.services import create_recipe

API_KEY = "test-gemini-key"


def png(size: tuple[int, int] = (2000, 1500)) -> bytes:
    """Return a PNG of the given size."""
    buffer = io.BytesIO()
    Image.new("RGB", size, "orange").save(buffer, "PNG")
    return buffer.getvalue()


def image_answer(data: bytes) -> tuple[int, dict]:
    """A successful generateContent answer carrying `data` as inline image."""
    parts = [{"text": "Here you go"}, {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode()}}]
    return 200, {"candidates": [{"content": {"parts": parts}}]}


def error_answer(status: int, message: str) -> tuple[int, dict]:
    """A Google API error answer."""
    return status, {"error": {"code": status, "message": message, "status": "ERROR"}}


class FakeGemini:
    """A local server answering POST requests from a queue of answers; records every request."""

    def __init__(self) -> None:
        self.answers: list[tuple[int, dict]] = []
        self.requests: list[dict] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append({"path": self.path, "key": self.headers.get("x-goog-api-key"), "body": body})
                status, answer = fake.answers.pop(0) if fake.answers else image_answer(png())
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/generate"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def prompts(self) -> list[str]:
        """The prompt text of every request received."""
        return [request["body"]["contents"][0]["parts"][0]["text"] for request in self.requests]


@pytest.fixture
def gemini(mocker, settings) -> Iterator[FakeGemini]:
    """Point the generator at a local fake Gemini server and configure a test key."""
    fake = FakeGemini()
    mocker.patch.object(image_generation, "ENDPOINT", fake.url)
    settings.GEMINI_API_KEY = API_KEY
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


def run(*args: str) -> tuple[str, str]:
    """Run the command and return its stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    call_command("generate_recipe_image", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def recipe_of(user, title: str, *ingredients: tuple[str, str]) -> Recipe:
    """Create a recipe with ingredients (quantity, name)."""
    return create_recipe(user, title=title, ingredients=[{"quantity": q, "name": n} for q, n in ingredients])


def with_image(recipe: Recipe) -> Recipe:
    """Give the recipe an existing stored image."""
    recipe.image.save("existing.webp", ContentFile(png((10, 10))), save=True)
    return recipe


@pytest.mark.django_db
def test_an_explicit_recipe_gets_a_generated_image_processed_like_an_upload(gemini, user):
    recipe = recipe_of(user, "Chili sin carne", ("400 g", "kidney beans"), ("1", "onion"))

    out, _err = run(str(recipe.pk), "--user", str(user.pk))

    recipe.refresh_from_db()
    assert recipe.image.name.startswith("recipes/") and recipe.image.name.endswith(".webp")
    with default_storage.open(recipe.image.name) as stored, Image.open(stored) as image:
        assert image.format == "WEBP"
        assert max(image.size) == 1600
    assert gemini.requests[0]["key"] == API_KEY
    assert f"Recipe {recipe.pk}: image stored." in out


@pytest.mark.django_db
def test_the_prompt_holds_title_ingredients_and_hints_but_no_other_recipe(gemini, user, other_user):
    recipe = recipe_of(user, "Chili sin carne", ("400 g", "kidney beans"), ("1", "onion"))
    recipe_of(user, "Pancakes", ("200 g", "flour"))
    recipe_of(other_user, "Secret stew", ("1", "mystery root"))

    run(str(recipe.pk), "--user", str(user.pk), "--prompt", "served in a blue bowl")

    [prompt] = gemini.prompts()
    for expected in ("Chili sin carne", "400 g kidney beans", "1 onion", "served in a blue bowl", "No text"):
        assert expected in prompt
    for foreign in ("Pancakes", "flour", "Secret stew", "mystery root", "other@example.com", "kai@example.com"):
        assert foreign not in prompt


@pytest.mark.django_db(transaction=True)
def test_an_explicit_recipe_with_an_image_gets_it_replaced_and_the_old_file_deleted(gemini, user):
    recipe = with_image(recipe_of(user, "Soup"))
    old_name = recipe.image.name

    run(str(recipe.pk), "--user", str(user.pk))

    recipe.refresh_from_db()
    assert recipe.image.name != old_name
    assert not default_storage.exists(old_name)


@pytest.mark.django_db
def test_missing_only_generates_for_the_users_recipes_without_an_image(gemini, user, other_user):
    without = recipe_of(user, "Soup")
    has_image = with_image(recipe_of(user, "Salad"))
    image_before = has_image.image.name
    foreign = recipe_of(other_user, "Stew")

    out, _err = run("--missing", "--user", str(user.pk))

    assert len(gemini.requests) == 1
    without.refresh_from_db(), has_image.refresh_from_db(), foreign.refresh_from_db()
    assert without.image
    assert has_image.image.name == image_before
    assert not foreign.image
    assert "Generated 1 image(s); 0 failed." in out


@pytest.mark.django_db
def test_a_recipe_of_another_user_is_refused_without_a_request(gemini, user, other_user):
    foreign = recipe_of(other_user, "Stew")

    with pytest.raises(CommandError, match="not found"):
        run(str(foreign.pk), "--user", str(user.pk))

    assert gemini.requests == []
    foreign.refresh_from_db()
    assert not foreign.image


@pytest.mark.django_db
@pytest.mark.parametrize(("args", "message"), [
    (["--missing"], "required: --user"),
    (["1"], "required: --user"),
    (["--user", "1"], "one of the arguments recipe_id --missing is required"),
    (["1", "--missing", "--user", "1"], "not allowed with argument"),
])
def test_the_command_needs_a_user_and_exactly_one_of_recipe_id_and_missing(gemini, user, args, message):
    with pytest.raises(CommandError, match=message):
        run(*args)

    assert gemini.requests == []


@pytest.mark.django_db
def test_output_writes_previews_and_stores_nothing(gemini, user, tmp_path: Path):
    soup, salad = recipe_of(user, "Soup"), recipe_of(user, "Salad")

    out, _err = run("--missing", "--user", str(user.pk), "--output", str(tmp_path / "previews"))

    soup.refresh_from_db(), salad.refresh_from_db()
    assert not soup.image and not salad.image
    for recipe in (soup, salad):
        path = tmp_path / "previews" / f"recipe-{recipe.pk}.webp"
        with Image.open(path) as image:
            assert image.format == "WEBP" and max(image.size) == 1600
        assert str(path) in out


@pytest.mark.django_db
def test_a_quota_error_is_reported_per_recipe_and_the_others_still_run(gemini, user):
    first, second = recipe_of(user, "Soup"), recipe_of(user, "Salad")
    gemini.answers = [error_answer(429, "You exceeded your current quota."), image_answer(png())]

    with pytest.raises(CommandError, match=f"Failed recipe IDs: {first.pk}"):
        out, err = io.StringIO(), io.StringIO()
        call_command("generate_recipe_image", "--missing", "--user", str(user.pk), stdout=out, stderr=err)

    assert f"Recipe {first.pk}: Gemini API error 429: You exceeded your current quota." in err.getvalue()
    assert "Generated 1 image(s); 1 failed." in out.getvalue()
    first.refresh_from_db(), second.refresh_from_db()
    assert not first.image and second.image


@pytest.mark.django_db
def test_an_invalid_key_ends_with_googles_message_and_never_shows_the_key(gemini, user):
    recipe = recipe_of(user, "Soup")
    gemini.answers = [error_answer(400, "API key not valid. Please pass a valid API key.")]
    out, err = io.StringIO(), io.StringIO()

    with pytest.raises(CommandError) as raised:
        call_command("generate_recipe_image", str(recipe.pk), "--user", str(user.pk), stdout=out, stderr=err)

    assert "Gemini API error 400: API key not valid." in err.getvalue()
    for text in (out.getvalue(), err.getvalue(), str(raised.value)):
        assert API_KEY not in text
    recipe.refresh_from_db()
    assert not recipe.image


@pytest.mark.django_db
def test_an_answer_without_an_image_is_an_error(gemini, user):
    recipe = recipe_of(user, "Soup")
    gemini.answers = [(200, {"candidates": [{"content": {"parts": [{"text": "No."}]}, "finishReason": "SAFETY"}]})]
    err = io.StringIO()

    with pytest.raises(CommandError):
        call_command("generate_recipe_image", str(recipe.pk), "--user", str(user.pk), stderr=err)

    assert "returned no image" in err.getvalue()


@pytest.mark.django_db
def test_a_missing_api_key_fails_before_any_request(gemini, user, settings):
    recipe_of(user, "Soup")
    settings.GEMINI_API_KEY = ""

    with pytest.raises(CommandError, match="GEMINI_API_KEY is not set"):
        run("--missing", "--user", str(user.pk))

    assert gemini.requests == []
