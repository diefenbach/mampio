"""Recipe image URLs are downloaded once and stored, through every entry point; failures are
reported without losing the recipe; image files leave storage with their recipe.

The network fetch is faked by the `fetch_image` / `image_server` fixtures (conftest). These tests
use real transactions, because downloads and file deletions run when the transaction commits.
"""

import io
import json
import logging

import pytest
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection, transaction
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext_lazy as _
from PIL import Image
from rest_framework.authtoken.models import Token

from mampio import mcp_server as server
from mampio.image_download import ImageDownloadError
from mampio.models import Recipe
from mampio.services import create_recipe, delete_account, set_owned_recipe_image
from mampio.tests.test_mcp import authorization_context
from mampio.tests.test_recipe_editor import editor_data

pytestmark = pytest.mark.django_db(transaction=True)

FAILED = "The image could not be downloaded: The image server could not be reached."


def downloaded_files() -> set[str]:
    """Names of all downloaded image files in storage."""
    try:
        return set(default_storage.listdir("recipes/downloaded")[1])
    except FileNotFoundError:
        return set()


def upload(name: str = "upload.png") -> SimpleUploadedFile:
    """A small PNG as a form upload."""
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "teal").save(buffer, "PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


@pytest.fixture
def api(client, user):
    """Send JSON to the REST API as `user`."""
    token, _created = Token.objects.get_or_create(user=user)

    def send(method: str, url: str, body: object = None):
        return getattr(client, method)(
            url, json.dumps(body) if body is not None else None,
            content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token.key}",
        )
    return send


@pytest.fixture
def mcp(user):
    """The MCP request context of `user`."""
    return authorization_context(Token.objects.get_or_create(user=user)[0])


# Downloads through every entry point


def test_the_new_recipe_form_stores_the_image_and_never_renders_the_url(client, user, image_server):
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-create"),
                           {"title": "Soup", "image_url": "https://example.com/soup.jpg"}, follow=True)

    recipe = Recipe.objects.get(user=user)
    image_server.assert_called_once_with("https://example.com/soup.jpg")
    assert recipe.image.name.startswith("recipes/downloaded/")
    assert default_storage.exists(recipe.image.name)
    page = response.content.decode()
    assert f'src="{recipe.image.url}"' in page
    assert "https://example.com/soup.jpg" not in page.replace('value="https://example.com/soup.jpg"', "")


def test_the_new_recipe_form_saves_the_recipe_and_warns_when_the_download_fails(client, user):
    client.force_login(user)

    response = client.post(reverse("mampio:recipe-create"),
                           {"title": "Soup", "image_url": "http://169.254.169.254/x.jpg"}, follow=True)

    recipe = Recipe.objects.get(user=user)
    assert not recipe.image
    assert recipe.image_url == "http://169.254.169.254/x.jpg"
    messages = [str(message) for message in response.context["messages"]]
    assert FAILED in messages
    assert "recipe-placeholder.svg" in response.content.decode()


def test_the_failure_message_is_translated(client, user):
    client.force_login(user)

    with translation.override("de"):
        response = client.post(reverse("mampio:recipe-create"), {"title": "Suppe", "image_url": "https://example.com/a.jpg"},
                               follow=True, HTTP_ACCEPT_LANGUAGE="de")

    assert "Das Bild konnte nicht heruntergeladen werden: Der Bildserver war nicht erreichbar." in [
        str(message) for message in response.context["messages"]
    ]


def test_the_failure_is_logged_in_english(user, caplog):
    with caplog.at_level(logging.WARNING, logger="mampio.services"), translation.override("de"):
        recipe = create_recipe(user, title="Soup", image_url="https://example.com/a.jpg")

    assert f"Recipe {recipe.pk}: image download failed: The image server could not be reached." in caplog.messages


def test_the_editor_downloads_a_changed_url_and_deletes_the_replaced_download(client, user, image_server):
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/first.jpg")
    first = recipe.image.name
    client.force_login(user)

    client.post(reverse("mampio:recipe-update", args=[recipe.pk]),
                editor_data(recipe, image_url="https://example.com/second.jpg"))

    recipe.refresh_from_db()
    assert image_server.call_args.args == ("https://example.com/second.jpg",)
    assert recipe.image.name.startswith("recipes/downloaded/") and recipe.image.name != first
    assert default_storage.exists(recipe.image.name)
    assert not default_storage.exists(first)


def test_the_editor_does_not_download_an_unchanged_url_again(client, user, image_server):
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")
    stored = recipe.image.name
    client.force_login(user)

    client.post(reverse("mampio:recipe-update", args=[recipe.pk]),
                editor_data(recipe, title="Better soup", image_url="https://example.com/soup.jpg"))

    recipe.refresh_from_db()
    assert image_server.call_count == 1
    assert recipe.image.name == stored


def test_an_uploaded_file_wins_over_a_url_in_the_same_save(client, user, image_server):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)

    client.post(reverse("mampio:recipe-update", args=[recipe.pk]),
                editor_data(recipe, image=upload("mine.png"), image_url="https://example.com/soup.jpg"))

    recipe.refresh_from_db()
    image_server.assert_not_called()
    assert recipe.image
    assert not recipe.image.name.startswith("recipes/downloaded/")
    assert recipe.image_url == "https://example.com/soup.jpg"


def test_clearing_the_url_removes_a_downloaded_image(client, user, image_server):
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")
    stored = recipe.image.name
    client.force_login(user)

    client.post(reverse("mampio:recipe-update", args=[recipe.pk]), editor_data(recipe, image_url=""))

    recipe.refresh_from_db()
    assert not recipe.image
    assert not default_storage.exists(stored)


def test_clearing_the_url_keeps_an_uploaded_image(client, user, image_server):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    url = reverse("mampio:recipe-update", args=[recipe.pk])
    client.post(url, editor_data(recipe, image=upload(), image_url="https://example.com/soup.jpg"))
    recipe.refresh_from_db()
    uploaded = recipe.image.name

    client.post(url, editor_data(recipe, image_url=""))

    recipe.refresh_from_db()
    assert recipe.image.name == uploaded
    assert default_storage.exists(uploaded)


def test_the_api_reports_a_failed_download_and_still_creates_the_recipe(api, user):
    response = api("post", reverse("recipe-list"), {"title": "Soup", "image_url": "https://example.com/soup.jpg"})

    assert response.status_code == 201
    body = response.json()
    assert body["picture_url"] == ""
    assert body["image_download_error"] == FAILED
    assert Recipe.objects.filter(user=user, title="Soup").exists()


def test_an_api_update_downloads_a_new_url_and_ignores_unrelated_changes(api, user, image_server):
    recipe = create_recipe(user, title="Soup")
    detail = reverse("recipe-detail", args=[recipe.pk])

    changed = api("patch", detail, {"image_url": "https://example.com/soup.jpg"}).json()
    renamed = api("patch", detail, {"title": "Better soup"}).json()

    assert image_server.call_count == 1
    assert changed["picture_url"].startswith("http://testserver/media/recipes/downloaded/")
    assert renamed["picture_url"] == changed["picture_url"]


def test_a_picture_that_cannot_be_stored_is_reported_and_does_not_fail_the_saved_recipes(
    api, user, image_server, media_folder, caplog
):
    (media_folder / "recipes").write_bytes(b"a file where the folder should be")
    records = [{"title": title, "image_url": "https://example.com/soup.jpg"} for title in ("Soup", "Stew")]

    response = api("post", reverse("recipe-import-json"), records)

    assert response.status_code == 201, response.content
    failed = "The image could not be downloaded: An unexpected error occurred."
    assert [recipe["image_download_error"] for recipe in response.json()] == [failed, failed]
    assert Recipe.objects.filter(user=user).count() == 2
    assert [bool(record.exc_info) for record in caplog.records if record.name == "mampio.services"] == [True, True]


def test_the_download_runs_after_the_recipe_is_committed(api, user, fetch_image, image_server):
    seen = []

    def fetch(url):
        seen.append((connection.in_atomic_block, Recipe.objects.filter(user=user).exists()))
        return image_server.return_value
    fetch_image.side_effect = fetch

    api("post", reverse("recipe-list"), {"title": "Soup", "image_url": "https://example.com/soup.jpg"})

    assert seen == [(False, True)]


def test_mcp_reports_a_failed_download_without_a_tool_error(mcp, user):
    created = server.create_recipe(ctx=mcp, title="Soup", image_url="https://example.com/soup.jpg")
    updated = server.update_recipe(ctx=mcp, recipe_id=created["id"], changes={"image_url": "https://example.com/other.jpg"})

    for result in (created, updated):
        assert result["picture_url"] == ""
        assert result["image_download_error"] == FAILED


def test_mcp_update_stores_a_new_image(mcp, user, image_server):
    created = server.create_recipe(ctx=mcp, title="Soup")

    updated = server.update_recipe(ctx=mcp, recipe_id=created["id"], changes={"image_url": "https://example.com/soup.jpg"})

    assert updated["picture_url"].startswith("/media/recipes/downloaded/")
    assert "image_download_error" not in updated


@pytest.mark.parametrize("entry", ["web", "api", "mcp"])
def test_imports_download_each_image_and_report_the_failed_ones(client, api, mcp, user, fetch_image, entry):
    picture = io.BytesIO()
    Image.new("RGB", (8, 8)).save(picture, "PNG")
    fetch_image.side_effect = lambda url, deadline: picture.getvalue() if "good" in url else fetch_image_failure()
    records = [{"title": "Good", "image_url": "https://example.com/good.jpg"},
               {"title": "Bad", "image_url": "https://example.com/bad.jpg"}]

    if entry == "web":
        client.force_login(user)
        response = client.post(reverse("mampio:import-json"), {"json_data": json.dumps(records)}, follow=True)
        assert "The image of 1 recipe could not be downloaded." in [str(m) for m in response.context["messages"]]
    elif entry == "api":
        body = api("post", reverse("recipe-import-json"), records).json()
        assert {item["title"]: item.get("image_download_error") for item in body} == {"Good": None, "Bad": FAILED}
    else:
        body = server.import_recipes(recipes=records, ctx=mcp)
        assert {item["title"]: item.get("image_download_error") for item in body} == {"Good": None, "Bad": FAILED}

    assert Recipe.objects.get(user=user, title="Good").image.name.startswith("recipes/downloaded/")
    assert not Recipe.objects.get(user=user, title="Bad").image


def fetch_image_failure() -> bytes:
    raise ImageDownloadError(_("The image server could not be reached."))


# A recipe that changes or disappears during the download


@pytest.mark.parametrize("change", ["url", "upload", "delete"])
def test_a_download_is_dropped_when_the_recipe_changed_meanwhile(user, fetch_image, image_server, change):
    before = downloaded_files()

    def fetch(url):
        recipe = Recipe.objects.get(user=user)
        if change == "url":
            Recipe.objects.filter(pk=recipe.pk).update(image_url="https://example.com/newer.jpg")
        elif change == "upload":
            Recipe.objects.filter(pk=recipe.pk).update(image="recipes/uploaded-meanwhile.png")
        else:
            recipe.delete()
        return image_server.return_value
    fetch_image.side_effect = fetch

    create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")

    assert downloaded_files() == before
    recipe = Recipe.objects.filter(user=user).first()
    if change == "url":
        assert recipe is not None and not recipe.image
    elif change == "upload":
        assert recipe is not None and recipe.image.name == "recipes/uploaded-meanwhile.png"
    else:
        assert recipe is None


# Image files leave storage with their recipe


@pytest.mark.parametrize("entry", ["web", "api", "mcp"])
def test_deleting_a_recipe_deletes_its_image_file(client, api, mcp, user, image_server, entry):
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")
    stored = recipe.image.name
    assert default_storage.exists(stored)

    if entry == "web":
        client.force_login(user)
        client.post(reverse("mampio:recipe-delete", args=[recipe.pk]))
    elif entry == "api":
        api("delete", reverse("recipe-detail", args=[recipe.pk]))
    else:
        server.delete_recipe(ctx=mcp, recipe_id=recipe.pk)

    assert not Recipe.objects.filter(pk=recipe.pk).exists()
    assert not default_storage.exists(stored)


def test_deleting_a_user_deletes_their_recipe_images(user, image_server):
    stored = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg").image.name

    get_user_model().objects.filter(pk=user.pk).delete()

    assert not default_storage.exists(stored)


def test_a_rolled_back_delete_keeps_the_image_file(user, image_server):
    recipe = create_recipe(user, title="Soup", image_url="https://example.com/soup.jpg")
    pk, stored = recipe.pk, recipe.image.name

    with pytest.raises(RuntimeError), transaction.atomic():
        recipe.delete()
        raise RuntimeError

    assert Recipe.objects.filter(pk=pk).exists()
    assert default_storage.exists(stored)


@pytest.mark.parametrize("change", ["replace", "clear"])
def test_replacing_or_clearing_an_uploaded_image_deletes_the_old_file(client, user, change):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    url = reverse("mampio:recipe-update", args=[recipe.pk])
    client.post(url, editor_data(recipe, image=upload("old.png")))
    recipe.refresh_from_db()
    old = recipe.image.name

    extra = {"image": upload("new.png")} if change == "replace" else {"image-clear": "on"}
    client.post(url, editor_data(recipe, **extra))

    recipe.refresh_from_db()
    assert not default_storage.exists(old)
    assert bool(recipe.image) is (change == "replace")
    if recipe.image:
        assert default_storage.exists(recipe.image.name)


@pytest.mark.parametrize("ai_generated", [False, True], ids=["uploaded", "generated"])
def test_a_picture_from_a_url_deletes_the_uploaded_or_generated_file_it_replaces(
    api, user, image_server, media_folder, ai_generated
):
    recipe = create_recipe(user, title="Soup")
    old = set_owned_recipe_image(
        user, recipe_id=recipe.pk, data=image_server.return_value, ai_generated=ai_generated
    ).image.name

    response = api("patch", reverse("recipe-detail", args=[recipe.pk]), {"image_url": "https://example.com/soup.jpg"})

    assert response.status_code == 200, response.content
    recipe.refresh_from_db()
    assert recipe.image.name.startswith("recipes/downloaded/")
    assert default_storage.exists(recipe.image.name)
    assert not default_storage.exists(old)
    delete_account(user)
    assert [path for path in media_folder.rglob("*") if path.is_file()] == []


def test_a_failed_download_keeps_the_uploaded_picture(api, user):
    recipe = create_recipe(user, title="Soup")
    old = set_owned_recipe_image(user, recipe_id=recipe.pk, data=upload().read()).image.name

    body = api("patch", reverse("recipe-detail", args=[recipe.pk]), {"image_url": "https://example.com/soup.jpg"}).json()

    assert body["image_download_error"] == FAILED
    recipe.refresh_from_db()
    assert recipe.image.name == old
    assert default_storage.exists(old)


def test_a_file_that_cannot_be_deleted_does_not_keep_the_other_files_of_a_deleted_account(user, media_folder, caplog):
    recipes = [create_recipe(user, title=title) for title in ("Soup", "Stew", "Salad")]
    paths = [
        media_folder / set_owned_recipe_image(user, recipe_id=recipe.pk, data=upload().read()).image.name
        for recipe in recipes
    ]
    paths[1].unlink()
    (paths[1] / "blocked").mkdir(parents=True)  # a folder that is not empty cannot be deleted

    delete_account(user)

    assert [path.exists() for path in paths] == [False, True, False]
    assert any(record.levelname == "ERROR" and record.exc_info for record in caplog.records)


def test_an_editor_save_that_fails_validation_keeps_the_old_file(client, user):
    recipe = create_recipe(user, title="Soup")
    client.force_login(user)
    url = reverse("mampio:recipe-update", args=[recipe.pk])
    client.post(url, editor_data(recipe, image=upload("old.png")))
    recipe.refresh_from_db()
    old = recipe.image.name

    response = client.post(url, editor_data(recipe, title="", **{"image-clear": "on"}))

    assert response.status_code == 422
    recipe.refresh_from_db()
    assert recipe.image.name == old
    assert default_storage.exists(old)


# Existing recipes: the management command


def test_the_command_downloads_missing_images_and_prints_only_counts_and_ids(user, other_user, fetch_image, image_server):
    good = Recipe.objects.create(user=user, title="Private title", image_url="https://example.com/good.jpg")
    bad = Recipe.objects.create(user=user, title="Other private title", image_url="https://example.com/bad.jpg")
    foreign = Recipe.objects.create(user=other_user, title="Foreign", image_url="https://example.com/good.jpg")
    Recipe.objects.create(user=user, title="No URL")
    picture = image_server.return_value
    fetch_image.side_effect = lambda url: picture if "good" in url else fetch_image_failure()
    out = io.StringIO()

    call_command("download_recipe_images", "--user", str(user.pk), stdout=out)

    for recipe in (good, bad, foreign):
        recipe.refresh_from_db()
    assert good.image.name.startswith("recipes/downloaded/")
    assert not bad.image and not foreign.image
    assert out.getvalue() == f"Downloaded 1 image(s); 1 failed.\nFailed recipe IDs: {bad.pk}\n"
    assert user.email not in out.getvalue()


def test_the_command_dry_run_only_counts(user, other_user, fetch_image):
    Recipe.objects.create(user=user, title="A", image_url="https://example.com/a.jpg")
    Recipe.objects.create(user=other_user, title="B", image_url="https://example.com/b.jpg")
    Recipe.objects.create(user=user, title="C")
    counts = []
    for args in ([], ["--user", str(user.pk)]):
        out = io.StringIO()
        call_command("download_recipe_images", "--dry-run", *args, stdout=out)
        counts.append(out.getvalue())

    assert counts == ["2 recipe(s) would be downloaded.\n", "1 recipe(s) would be downloaded.\n"]
    fetch_image.assert_not_called()
