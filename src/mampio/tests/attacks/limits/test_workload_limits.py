"""One account must not be able to keep the site busy: limits on the size of recipes, lists and imports, on the
records of a user, and on how often and how many at a time the expensive work (pictures, imports, shared pages, large reads) runs."""

import datetime
import fcntl
import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test.client import BOUNDARY, MULTIPART_CONTENT, encode_multipart
from django.urls import reverse
from django.utils import timezone
from rest_framework.renderers import JSONRenderer
from rest_framework.throttling import SimpleRateThrottle

from accounts.models import DeviceToken, User
from mampio.models import Article, MealPlanEntry, Recipe, RecipeIngredient, RecipeStep, ShoppingItem, ShoppingList
from mampio.recipe_pdf import build_recipe_pdf
from mampio.services import create_recipe, create_shopping_list, share_recipe
from mampio.tests.gemini import png
from mampio.tests.language import browser_language
from mampio.tests.mcp_client import rpc as rpc
from mampio.tests.test_recipe_editor import editor_data
from mampio.tests.tokens import token_for

pytestmark = pytest.mark.django_db

START = 1_800_000_000.0


@pytest.fixture
def clock(mocker):
    """Freeze the rate limits' clock at START; tests move it by setting `return_value`."""
    return mocker.patch.object(SimpleRateThrottle, "timer", return_value=START)


@pytest.fixture
def api(client, user):
    """Send a JSON request to the API with the user's token."""
    headers = {"HTTP_AUTHORIZATION": f"Bearer {token_for(user).key}"}

    def send(method: str, name: str, data: object = None, args: list[int] | None = None, **extra):
        return getattr(client, method)(
            reverse(name, args=args), json.dumps(data), content_type="application/json", **headers, **extra
        )

    return send


@pytest.fixture
def busy_slots(settings) -> Iterator[None]:
    """Hold every picture slot, as other workers of the same server would."""
    held = []
    for number in range(2):
        lock = open(Path(settings.PICTURE_SLOTS_DIR) / f"mampio-picture-{number}.lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held.append(lock)
    yield
    for lock in held:
        lock.close()


def ingredients(count: int) -> list[dict[str, str]]:
    return [{"name": f"Ingredient {n}"} for n in range(count)]


def steps(count: int) -> list[dict[str, str]]:
    return [{"text": f"Step {n}"} for n in range(count)]


# The size of one recipe


@pytest.mark.parametrize(("field", "lines", "message"), [
    ("ingredients", ingredients(101), "A recipe can have at most 100 ingredients."),
    ("steps", steps(101), "A recipe can have at most 100 steps."),
])
def test_the_api_refuses_a_recipe_with_too_many_lines(api, user, field, lines, message):
    created = api("post", "recipe-list", {"title": "Huge", field: lines})
    recipe = create_recipe(user, title="Soup", ingredients=ingredients(1), steps=steps(1))
    changed = api("patch", "recipe-detail", {field: lines}, [recipe.pk])
    imported = api("post", "recipe-import-json", [{"title": "Fine"}, {"title": "Huge", field: lines}])

    for response in (created, changed, imported):
        assert response.status_code == 400
        assert message in response.content.decode()
    assert list(Recipe.objects.values_list("title", flat=True)) == ["Soup"]
    assert (recipe.ingredients.count(), recipe.steps.count()) == (1, 1)


def test_a_recipe_at_the_limit_is_saved(api):
    response = api("post", "recipe-list", {"title": "Big", "ingredients": ingredients(100), "steps": steps(100)})

    assert response.status_code == 201
    recipe = Recipe.objects.get()
    assert [line.position for line in recipe.ingredients.all()] == list(range(1, 101))
    assert recipe.steps.count() == 100


@pytest.mark.parametrize(("prefix", "field", "message"), [
    ("ingredients", "name", "A recipe can have at most 100 ingredients."),
    ("steps", "text", "A recipe can have at most 100 steps."),
])
def test_the_editor_refuses_too_many_lines_and_keeps_the_recipe(client, user, prefix, field, message):
    recipe = create_recipe(user, title="Soup", ingredients=ingredients(1), steps=steps(1))
    data = editor_data(recipe, **{f"{prefix}-TOTAL_FORMS": "101"})
    data |= {f"{prefix}-{n}-{field}": f"Line {n}" for n in range(1, 101)}
    data |= {f"{prefix}-{n}-ORDER": str(n + 1) for n in range(1, 101)}
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-update", args=[recipe.pk]), data)

    assert response.status_code == 422
    assert message in response.content.decode()
    assert (recipe.ingredients.count(), recipe.steps.count()) == (1, 1)


@pytest.mark.django_db(transaction=True)
def test_an_assistant_is_told_about_the_limit(rpc, user):
    result = rpc("tools/call", {
        "name": "create_recipe", "arguments": {"title": "Huge", "ingredients": ingredients(101), "steps": steps(1)},
    })

    assert result["isError"]
    assert "A recipe can have at most 100 ingredients." in result["content"][0]["text"]
    assert not Recipe.objects.exists()


def test_the_shared_page_of_a_recipe_made_to_be_slow_answers_quickly(client, user):
    # Every ingredient name holds about 60 nouns and every step about 400 words: comparing each noun with each word
    # took 7 seconds for this recipe, and minutes for one at the limits.
    def word(number: int) -> str:
        letters = ""
        for _ in range(4):
            number, letter = divmod(number, 26)
            letters += chr(97 + letter)
        return letters

    names = [" ".join("Q" + word(n * 50 + k) for k in range(42)) for n in range(40)]
    texts = [" ".join("z" + word(n * 7919 + k * 31) for k in range(330)) for n in range(10)]
    recipe = create_recipe(user, title="Slow", ingredients=[{"name": n, "quantity": "1 g"} for n in names], steps=texts)
    recipe = share_recipe(user, recipe_id=recipe.pk)

    started = time.monotonic()
    response = client.get(reverse("recipe-public", args=[recipe.share_token]))

    assert response.status_code == 200
    assert time.monotonic() - started < 1.5


# Imports


@pytest.mark.django_db(transaction=True)
def test_an_import_downloads_only_the_first_pictures(api, image_server):
    records = [{"title": f"R{n}", "image_url": f"https://example.com/{n}.png"} for n in range(30)]

    response = api("post", "recipe-import-json", records)

    assert response.status_code == 201
    assert image_server.call_count == 20
    recipes = response.json()
    assert len(recipes) == 30
    assert all(recipe["picture_url"] and "image_download_error" not in recipe for recipe in recipes[:20])
    assert all("too many pictures" in recipe["image_download_error"] for recipe in recipes[20:])
    # The URL stays, so the picture can still be fetched later.
    assert not Recipe.objects.filter(image_url="").exists()


@pytest.mark.django_db(transaction=True)
def test_an_import_stops_downloading_from_slow_hosts_after_its_time(api, fetch_image, mocker):
    now = [1000.0]
    mocker.patch("time.monotonic", side_effect=lambda: now[0])

    def slow(url, deadline=None):
        now[0] += 10
        return png((8, 8))

    fetch_image.side_effect = slow
    records = [{"title": f"R{n}", "image_url": f"https://example.com/{n}.png"} for n in range(10)]

    assert api("post", "recipe-import-json", records).status_code == 201

    assert fetch_image.call_count == 2
    assert [call.args[1] for call in fetch_image.call_args_list] == [1015.0, 1015.0]


@pytest.mark.parametrize(("name", "records", "message"), [
    ("recipe-import-json", [{"title": "R"}] * 201, "An import can hold at most 200 recipes."),
    ("recipe-import-json", [{"title": "R", "ingredients": ingredients(100)}] * 51,
     "The recipes of an import can have at most 5000 ingredients and steps together."),
    ("shopping-list-import-json", [{"title": "L", "date": "2026-12-24"}] * 201, "An import can hold at most 200 shopping lists."),
    ("shopping-list-import-json", [{"title": "L", "date": "2026-12-24", "items": ingredients(251)}] * 4,
     "The shopping lists of an import can have at most 1000 items together."),
])
def test_an_import_over_a_limit_is_refused_as_a_whole(api, client, user, name, records, message):
    response = api("post", name, records)

    assert response.status_code == 400
    assert response.json()["detail"] == message
    client.force_login(user)
    page = client.post(reverse("mampio:import-json"), {"json_data": json.dumps(records)})
    assert message in page.content.decode()
    assert not Recipe.objects.exists() and not ShoppingList.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_an_assistants_import_over_a_limit_is_refused(rpc, user):
    result = rpc("tools/call", {"name": "import_recipes", "arguments": {"recipes": [{"title": "R"}] * 201}})

    assert result["isError"]
    assert "An import can hold at most 200 recipes." in result["content"][0]["text"]
    assert not Recipe.objects.exists()


def test_imports_are_limited_per_user_and_hour_across_web_and_api(api, client, user, other_user, clock):
    for _ in range(30):
        assert api("post", "recipe-import-json", [{"title": "R"}]).status_code == 201
    clock.return_value = START + 600

    refused = api("post", "shopping-list-import-json", [{"title": "L", "date": "2026-12-24"}])
    client.force_login(user)
    page = client.post(reverse("mampio:import-json"), {"json_data": '{"title": "R"}'})

    assert refused.status_code == 429
    assert refused["Retry-After"] == "3000"
    assert "Too many requests. Please try again in 50 minutes." in page.content.decode()
    assert Recipe.objects.count() == 30 and not ShoppingList.objects.exists()
    client.force_login(other_user)
    assert client.post(reverse("mampio:import-json"), {"json_data": '{"title": "R"}'}).status_code == 302

    clock.return_value = START + 3601
    assert api("post", "recipe-import-json", [{"title": "R"}]).status_code == 201


def test_an_import_refused_for_the_moment_can_be_repeated_with_its_idempotency_key(api, clock):
    for _ in range(30):
        api("post", "recipe-import-json", [{"title": "R"}])
    refused = api("post", "recipe-import-json", [{"title": "Again"}], HTTP_IDEMPOTENCY_KEY="k1")
    clock.return_value = START + 3601

    repeated = api("post", "recipe-import-json", [{"title": "Again"}], HTTP_IDEMPOTENCY_KEY="k1")

    assert (refused.status_code, repeated.status_code) == (429, 201)


# Pictures


def test_an_upload_waits_for_a_free_slot_and_is_then_refused(api, client, user, busy_slots, mocker):
    mocker.patch("mampio.services.UPLOAD_SLOT_WAIT", 0.2)
    recipe = create_recipe(user, title="Soup")
    token = token_for(user).key

    response = client.put(
        reverse("recipe-image", args=[recipe.pk]), *_multipart(png((8, 8))), HTTP_AUTHORIZATION=f"Bearer {token}"
    )

    assert response.status_code == 429
    assert response.json()["detail"] == "The server is busy with other pictures. Please try again in a moment."
    recipe.refresh_from_db()
    assert not recipe.image


def _multipart(data: bytes) -> tuple[bytes, str]:
    return encode_multipart(BOUNDARY, {"image": SimpleUploadedFile("a.png", data, "image/png")}), MULTIPART_CONTENT


@pytest.mark.django_db(transaction=True)
def test_a_download_without_a_free_slot_keeps_the_recipe_and_says_why(api, image_server, busy_slots):
    response = api("post", "recipe-list", {"title": "Soup", "image_url": "https://example.com/soup.png"})

    assert response.status_code == 201
    assert "The server is busy with other pictures." in response.json()["image_download_error"]
    image_server.assert_not_called()


def test_generating_needs_a_free_slot_and_does_not_use_up_a_picture(client, user, busy_slots, settings, mocker):
    settings.GEMINI_API_KEY = "key"
    urlopen = mocker.patch("urllib.request.urlopen")
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-generate-picture", args=[recipe.pk]), HTTP_HX_REQUEST="true")

    assert "The server is busy with other pictures." in response.content.decode()
    urlopen.assert_not_called()
    assert not user.generated_pictures.exists()


@pytest.mark.django_db(transaction=True)
def test_pictures_are_limited_per_user_and_hour(api, user, other_user, image_server, clock):
    recipe = create_recipe(user, title="Soup")
    for n in range(100):
        clock.return_value = START + n
        assert "image_download_error" not in api(
            "patch", "recipe-detail", {"image_url": f"https://example.com/{n}.png"}, [recipe.pk]
        ).json()

    limited = api("patch", "recipe-detail", {"image_url": "https://example.com/last.png"}, [recipe.pk])

    assert limited.status_code == 200
    assert "Too many requests." in limited.json()["image_download_error"]
    assert image_server.call_count == 100
    other = create_recipe(other_user, title="Theirs", image_url="https://example.com/other.png")
    assert other.image_download_error == ""


@pytest.mark.django_db(transaction=True)
def test_uploads_in_the_web_forms_count_toward_the_hourly_pictures(client, api, user, image_server, clock):
    client.force_login(user)
    recipe = create_recipe(user, title="Soup")
    for n in range(99):
        assert "image_download_error" not in api(
            "patch", "recipe-detail", {"image_url": f"https://example.com/{n}.png"}, [recipe.pk]
        ).json()
    new_url, edit_url = reverse("mampio:recipe-create"), reverse("mampio:recipe-update", args=[recipe.pk])

    def picture() -> SimpleUploadedFile:
        return SimpleUploadedFile("a.png", png((8, 8)), "image/png")

    # The 100th picture of the hour still goes in, the next ones are refused in both forms.
    assert client.post(new_url, {"title": "Cake", "servings": 2, "image": picture()}).status_code == 302
    refused_new = client.post(new_url, {"title": "Pie", "servings": 2, "image": picture()})
    refused_edit = client.post(edit_url, {**editor_data(recipe), "image": picture()})

    for refused in (refused_new, refused_edit):
        assert "Too many requests." in refused.content.decode()
    assert set(user.recipes.values_list("title", flat=True)) == {"Soup", "Cake"}
    # Saving without a new picture is not held up.
    assert client.post(edit_url, editor_data(recipe)).status_code == 302


@pytest.mark.django_db(transaction=True)
def test_the_operators_download_command_is_not_limited(user, image_server, mocker):
    Recipe.objects.bulk_create(
        Recipe(user=user, title=f"R{n}", image_url="https://example.com/a.png") for n in range(105)
    )

    call_command("download_recipe_images")

    assert not Recipe.objects.filter(image="").exists()


@pytest.fixture
def disk_storage(settings, tmp_path):
    """Store pictures as files, as in production; the PDF reads them by path."""
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


def test_a_huge_picture_stored_earlier_is_left_out_of_the_pdf(user, disk_storage):
    recipe = create_recipe(user, title="Soup")
    recipe.image.save("huge.png", ContentFile(png((9000, 9000))))

    assert b"/Subtype /Image" not in build_recipe_pdf(recipe)


def test_a_large_picture_stored_earlier_is_scaled_down_in_the_pdf(user, disk_storage):
    recipe = create_recipe(user, title="Soup")
    recipe.image.save("large.png", ContentFile(png((3200, 1600))))

    pdf = build_recipe_pdf(recipe)

    assert b"/Width 1600" in pdf and b"/Width 3200" not in pdf


# Shared pages


def test_shared_pages_are_limited_per_forwarded_client_ip(client, user, clock):
    recipe = share_recipe(user, recipe_id=create_recipe(user, title="Soup").pk)
    url = reverse("recipe-public", args=[recipe.share_token])
    for _ in range(60):
        assert client.get(url, HTTP_X_FORWARDED_FOR="203.0.113.1").status_code == 200
    clock.return_value = START + 15

    refused = client.get(url, HTTP_X_FORWARDED_FOR="198.51.100.7, 203.0.113.1")

    assert refused.status_code == 429
    assert refused["Retry-After"] == "45"
    assert client.get(url, HTTP_X_FORWARDED_FOR="203.0.113.2").status_code == 200


# Large reads: the work of a full sync grows with the text of the recipes


SYNC_URL = "/api/v1/sync/changes/"
RECIPES_URL = "/api/v1/recipes/"


def device(user: User) -> dict[str, str]:
    """Headers of a newly signed-in device of the user."""
    return {"HTTP_AUTHORIZATION": f"Bearer {DeviceToken.issue(user, 'iPhone')}"}


def large_read_lock(settings) -> Path:
    return Path(settings.PICTURE_SLOTS_DIR) / "mampio-large-read-0.lock"


def large_read_runs(settings) -> bool:
    """Whether some request holds the slot, seen from another worker."""
    with open(large_read_lock(settings), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


@pytest.fixture
def other_large_read(settings) -> Iterator[None]:
    """Hold the slot, as another worker answering a large read would."""
    with open(large_read_lock(settings), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


@pytest.fixture
def large_account(user) -> User:
    """A user whose recipes have 1.2 million characters of steps, last changed 30 days ago."""
    recipes = Recipe.objects.bulk_create([Recipe(user=user, title=f"Recipe {n}", position=n) for n in range(6)])
    RecipeStep.objects.bulk_create([
        RecipeStep(recipe=recipe, text="Stir the soup. " * 133, position=n) for recipe in recipes for n in range(1, 101)
    ])
    user.recipes.update(updated_at=timezone.now() - datetime.timedelta(days=30))
    return user


def days_ago(days: int) -> str:
    return (timezone.now() - datetime.timedelta(days=days)).isoformat()


@pytest.mark.parametrize(("url", "days"), [(SYNC_URL, None), (SYNC_URL, 60), (RECIPES_URL, None)],
                         ids=["full sync", "sync with an old cursor", "recipe list"])
def test_a_second_large_read_is_refused_until_the_first_is_done(client, large_account, other_large_read, url, days):
    refused = client.get(url, {} if days is None else {"since": days_ago(days)}, **device(large_account))

    assert refused.status_code == 429
    assert refused["Retry-After"] == "10"
    assert refused.json()["code"] == "too_many_requests"


def test_small_reads_get_through_while_a_large_one_runs(client, large_account, other_user, other_large_read):
    create_recipe(other_user, title="Soup", steps=steps(3))
    small, large = device(other_user), device(large_account)

    assert [recipe["title"] for recipe in client.get(SYNC_URL, **small).json()["recipes"]] == ["Soup"]
    assert [recipe["title"] for recipe in client.get(RECIPES_URL, **small).json()] == ["Soup"]
    # The large account itself only waits for its large reads.
    assert client.get(SYNC_URL, {"since": days_ago(1)}, **large).json()["recipes"] == []
    assert len(client.get(RECIPES_URL, {"summary": "true"}, **large).json()) == 6
    assert len(client.get(RECIPES_URL, {"limit": 2}, **large).json()) == 2


def test_an_expired_cursor_is_named_also_while_a_large_read_runs(client, large_account, other_large_read):
    """The app drops an expired cursor only after 410; a 429 would make it send the same one again."""
    assert client.get(SYNC_URL, {"since": days_ago(91)}, **device(large_account)).status_code == 410


def test_a_refused_reorder_changes_nothing(api, large_account, other_large_read):
    order = list(large_account.recipes.values_list("pk", flat=True))

    assert api("post", "recipe-reorder-recipes", {"recipe_ids": order[::-1]}).status_code == 429

    assert list(large_account.recipes.values_list("pk", flat=True)) == order


@pytest.mark.parametrize("url", [SYNC_URL, RECIPES_URL])
@pytest.mark.parametrize("fails", [False, True])
def test_the_slot_is_held_while_recipes_are_read_and_rendered_and_free_afterwards(
    client, settings, mocker, large_account, url, fails
):
    render = JSONRenderer.render
    held = {}

    def watched_query(execute, sql, params, many, context):
        if sql.startswith(f'SELECT "{RecipeStep._meta.db_table}"."id"'):
            held["reading the steps"] = large_read_runs(settings)
        return execute(sql, params, many, context)

    def watched(*args, **kwargs):
        held["rendering"] = large_read_runs(settings)
        if fails:
            raise RuntimeError("rendering failed")
        return render(*args, **kwargs)

    mocker.patch.object(JSONRenderer, "render", watched)
    client.raise_request_exception = False

    with connection.execute_wrapper(watched_query):
        response = client.get(url, **device(large_account))

    assert response.status_code == (500 if fails else 200)
    assert held == {"reading the steps": True, "rendering": True}
    assert not large_read_runs(settings)


# The records of one user


def test_a_list_holds_a_limited_number_of_items(api, client, user):
    shopping_list = create_shopping_list(user, title="Big")
    ShoppingItem.objects.bulk_create(
        ShoppingItem(shopping_list=shopping_list, name=f"Item {n}", position=n) for n in range(500)
    )

    refused = api("post", "shopping-list-add-item", {"name": "One more"}, [shopping_list.pk])
    merged = api("post", "shopping-list-add-item", {"name": "Item 3", "quantity": "2"}, [shopping_list.pk])
    client.force_login(user)
    page = client.post(reverse("mampio:item-create", args=[shopping_list.pk]), {"name": "One more"})

    assert refused.status_code == 400
    assert refused.json()["detail"] == "A shopping list can have at most 500 items."
    assert merged.status_code == 200
    assert page.status_code == 422
    assert "A shopping list can have at most 500 items." in page.content.decode()
    assert shopping_list.items.count() == 500


def test_a_user_has_a_limited_number_of_recipes(api, client, user, other_user):
    Recipe.objects.bulk_create(Recipe(user=user, title=f"R{n}", position=n) for n in range(1999))
    message = "You can have at most 2000 recipes. Delete some first."

    imported = api("post", "recipe-import-json", [{"title": "A"}, {"title": "B"}])
    last = api("post", "recipe-list", {"title": "Last"})
    refused = api("post", "recipe-list", {"title": "One more"})
    client.force_login(user)
    page = client.post(reverse("mampio:recipe-create"), {"title": "One more"})

    assert (imported.status_code, last.status_code, refused.status_code) == (400, 201, 400)
    assert refused.json()["detail"] == message
    assert message in page.content.decode()
    assert user.recipes.count() == 2000
    assert create_recipe(other_user, title="Theirs").pk


def test_a_users_recipes_hold_a_limited_number_of_lines(api, client, user):
    recipes = Recipe.objects.bulk_create(Recipe(user=user, title=f"R{n}", position=n) for n in range(500))
    RecipeIngredient.objects.bulk_create(RecipeIngredient(recipe=r, name="x", position=n) for r in recipes for n in range(60))
    RecipeStep.objects.bulk_create(RecipeStep(recipe=r, text="x", position=n) for r in recipes for n in range(40))
    recipe = Recipe.objects.create(user=user, title="Soup")
    message = "Your recipes can have at most 50000 ingredients and steps together. Delete some first."

    refused = api("patch", "recipe-detail", {"title": "New", "steps": [{"text": "Boil"}]}, [recipe.pk])
    client.force_login(user)
    page = client.post(reverse("mampio:recipe-update", args=[recipe.pk]), editor_data(recipe) | {
        "ingredients-TOTAL_FORMS": "1", "ingredients-0-name": "Salt", "ingredients-0-ORDER": "1",
    })

    assert refused.json()["detail"] == message
    assert page.status_code == 422
    assert message in page.content.decode()
    recipe.refresh_from_db()
    assert recipe.title == "Soup" and not recipe.steps.exists() and not recipe.ingredients.exists()
    # Shortening a recipe is always possible.
    assert api("patch", "recipe-detail", {"steps": []}, [recipes[0].pk]).status_code == 200


def test_a_user_has_a_limited_number_of_lists_and_items(api, client, user):
    message = "You can have at most 1000 shopping lists. Delete some first."
    ShoppingList.objects.bulk_create(ShoppingList(user=user, title=f"L{n}", position=n) for n in range(1000))

    refused = api("post", "shopping-list-list", {"title": "One more", "date": "2026-12-24"})
    client.force_login(user)
    page = client.post(reverse("mampio:create"), {"title": "One more", "date": "2026-12-24", "icon": "basket"})

    assert refused.json()["detail"] == message
    assert message in page.content.decode()
    assert user.shopping_lists.count() == 1000

    lists = list(user.shopping_lists.all()[:100])
    ShoppingItem.objects.bulk_create(ShoppingItem(shopping_list=shopping_list, name=f"I{n}", position=n) for shopping_list in lists for n in range(500))
    empty = user.shopping_lists.last()
    full = api("post", "shopping-list-add-item", {"name": "Milk"}, [empty.pk])
    assert full.json()["detail"] == "Your shopping lists can have at most 50000 items together. Delete some first."


def test_items_are_still_added_when_no_more_articles_are_remembered(api, user):
    Article.objects.bulk_create(Article(user=user, name=f"Article {n}") for n in range(5000))
    shopping_list = create_shopping_list(user, title="Today")

    response = api("post", "shopping-list-add-item", {"name": "Something new"}, [shopping_list.pk])

    assert response.status_code == 200
    assert shopping_list.items.get().name == "Something new"
    assert user.articles.count() == 5000


def test_the_editors_refuse_too_many_articles_and_departments(client, user):
    Article.objects.bulk_create(Article(user=user, name=f"Article {n}") for n in range(5000))
    count = user.departments.count()
    client.force_login(user)

    articles = client.post(reverse("mampio:articles"), {
        "articles-TOTAL_FORMS": "1", "articles-INITIAL_FORMS": "0", "articles-0-name": "New", "articles-0-department": "",
    })
    departments = client.post(reverse("mampio:departments"), {
        "departments-TOTAL_FORMS": "50", "departments-INITIAL_FORMS": "0",
        **{f"departments-{n}-name": f"D{n}" for n in range(50)},
    })

    assert "You can have at most 5000 saved articles. Delete some first." in articles.content.decode()
    assert "You can have at most 50 departments. Delete some first." in departments.content.decode()
    assert (user.articles.count(), user.departments.count()) == (5000, count)


def test_the_limits_are_explained_in_german(client, user):
    client.force_login(user)
    with browser_language(client, "de"):
        page = client.post(reverse("mampio:import-json"), {"json_data": json.dumps([{"title": "R"}] * 201)})

    assert "Ein Import kann höchstens 200 Rezepte enthalten." in page.content.decode()


def test_only_the_first_unknown_departments_of_a_request_get_suggestions(api):
    # Looking for similar departments takes about 0.1 seconds for a long name; an import can name 1000 of them.
    items = [{"name": f"Item {n}", "department": "Bakeryy"} for n in range(8)]

    response = api("post", "shopping-list-import-json", [{"title": "L", "date": "2026-12-24", "items": items}])

    assert response.status_code == 400
    errors = [item["department"] for item in response.json()["0"]["items"].values()]
    assert all(error["code"] == "department_not_found" for error in errors)
    assert [bool(error["candidates"]) for error in errors] == [True] * 5 + [False] * 3


def test_adding_a_week_to_a_list_counts_like_an_import(api, user, clock):
    recipe = create_recipe(user, title="Soup", ingredients=ingredients(1))
    MealPlanEntry.objects.create(user=user, recipe=recipe, date="2026-12-24", meal="dinner")
    week = {"week": "2026-12-24", "title": "Week"}
    for _ in range(30):
        assert api("post", "meal-plan-add-to-list", week).status_code == 200

    assert api("post", "meal-plan-add-to-list", week).status_code == 429
    assert user.shopping_lists.count() == 30
