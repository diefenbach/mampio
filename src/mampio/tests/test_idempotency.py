"""Idempotency keys on API writes (docs/sync.md): a retried write with the same key is answered from the first
response instead of being carried out again."""

import datetime
import io
import json
import os

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import OperationalError, connection
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from accounts.models import DeviceToken
from mampio.models import IdempotencyRecord, Recipe, ShoppingList
from mampio.services import create_item

pytestmark = pytest.mark.django_db

KEY = "6f1c7a52-3f4e-4a51-9a0e-6d0c1b9e2a11"


@pytest.fixture
def token(user):
    return DeviceToken.issue(user)


def send(client, method: str, path: str, token: str, body: object = None, key: str | None = KEY):
    headers = {"Authorization": f"Bearer {token}"}
    if key is not None:
        headers["Idempotency-Key"] = key
    data = json.dumps(body) if body is not None else None
    return getattr(client, method)(path, data, content_type="application/json", headers=headers)


def add_milk(client, token, shopping_list, key=KEY, quantity="1 l"):
    return send(client, "post", f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/", token,
                {"name": "Milk", "quantity": quantity}, key)


def test_a_retried_add_item_is_not_added_twice(client, token, shopping_list):
    first = add_milk(client, token, shopping_list)
    retry = add_milk(client, token, shopping_list)

    assert first.status_code == retry.status_code == 200
    assert retry.json() == first.json()
    assert retry["Idempotent-Replayed"] == "true"
    assert not first.has_header("Idempotent-Replayed")
    assert list(shopping_list.items.values_list("name", "quantity")) == [("Milk", "1 l")]


def test_without_a_key_a_retry_adds_again(client, token, shopping_list):
    add_milk(client, token, shopping_list, key=None)
    add_milk(client, token, shopping_list, key=None)

    assert shopping_list.items.get().quantity == "2 l"


def test_different_keys_are_different_writes(client, token, shopping_list):
    add_milk(client, token, shopping_list, key="first")
    add_milk(client, token, shopping_list, key="second")

    assert shopping_list.items.get().quantity == "2 l"


def test_a_retried_create_makes_one_list(client, user, token):
    first = send(client, "post", "/api/v1/shopping-lists/", token, {"title": "Offline"})
    retry = send(client, "post", "/api/v1/shopping-lists/", token, {"title": "Offline"})

    assert first.status_code == retry.status_code == 201
    assert retry.json()["id"] == first.json()["id"]
    assert user.shopping_lists.filter(title="Offline").count() == 1


def test_a_retried_delete_answers_like_the_first_time(client, token, shopping_list):
    item = create_item(shopping_list, name="Milk")

    first = send(client, "delete", f"/api/v1/shopping-items/{item.pk}/", token)
    retry = send(client, "delete", f"/api/v1/shopping-items/{item.pk}/", token)

    assert first.status_code == retry.status_code == 204
    assert retry["Idempotent-Replayed"] == "true"


def test_a_retried_patch_does_not_undo_a_later_change(client, token, shopping_list):
    item = create_item(shopping_list, name="Milk")
    path = f"/api/v1/shopping-items/{item.pk}/"
    send(client, "patch", path, token, {"checked": True})
    send(client, "patch", path, token, {"checked": False}, key="later")

    send(client, "patch", path, token, {"checked": True})

    item.refresh_from_db()
    assert item.checked is False


def test_an_error_is_replayed_too(client, token, shopping_list):
    first = add_milk(client, token, shopping_list, quantity="x" * 101)
    retry = add_milk(client, token, shopping_list, quantity="x" * 101)

    assert first.status_code == retry.status_code == 400
    assert retry.json() == first.json()
    assert retry["Idempotent-Replayed"] == "true"


@pytest.mark.parametrize("change", ["body", "path", "method"])
def test_the_same_key_for_another_request_is_refused(client, token, shopping_list, change):
    other_list = ShoppingList.objects.create(user=shopping_list.user, title="Other")
    add_milk(client, token, shopping_list)

    if change == "body":
        response = add_milk(client, token, shopping_list, quantity="2 l")
    elif change == "path":
        response = add_milk(client, token, other_list)
    else:
        response = send(client, "put", f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/", token,
                        {"name": "Milk", "quantity": "1 l"})

    assert response.status_code == 422
    assert response.json()["code"] == "idempotency_key_reused"
    assert shopping_list.items.get().quantity == "1 l"
    assert not other_list.items.exists()


def test_keys_belong_to_one_user(client, token, shopping_list, other_user):
    their_list = ShoppingList.objects.create(user=other_user, title="Theirs")
    their_token = DeviceToken.issue(other_user)

    add_milk(client, token, shopping_list)
    response = add_milk(client, their_token, their_list)

    assert response.status_code == 200
    assert not response.has_header("Idempotent-Replayed")
    assert their_list.items.get().name == "Milk"


@pytest.mark.parametrize("statement", ['INSERT INTO "shopping_shoppingitem"', 'UPDATE "shopping_idempotencyrecord"'])
def test_a_request_killed_before_or_after_its_write_leaves_nothing_and_frees_the_key(
    client, token, shopping_list, statement
):
    """gunicorn ends a worker that hits the timeout with SystemExit, wherever the request is at that moment."""
    def killed(execute, sql, params, many, context):
        if sql.startswith(statement):
            raise SystemExit(1)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(killed), pytest.raises(SystemExit):
        add_milk(client, token, shopping_list)
    assert not shopping_list.items.exists()
    retry = add_milk(client, token, shopping_list)

    assert retry.status_code == 200
    assert not retry.has_header("Idempotent-Replayed")
    assert list(shopping_list.items.values_list("name", "quantity")) == [("Milk", "1 l")]


def test_a_reservation_left_by_an_earlier_version_does_not_block_the_key(client, user, token, shopping_list):
    """Before ADR 0016 a reservation was committed first; a killed request left it without a response."""
    IdempotencyRecord.objects.create(user=user, key=KEY, fingerprint="0" * 64)

    assert add_milk(client, token, shopping_list).status_code == 200
    assert add_milk(client, token, shopping_list)["Idempotent-Replayed"] == "true"


def create_soup(client, token):
    return send(client, "post", "/api/v1/recipes/", token,
                {"title": "Soup", "image_url": "https://example.com/soup.jpg"})


@pytest.mark.django_db(transaction=True)
def test_a_request_killed_after_the_commit_is_replayed_not_repeated(client, user, token, fetch_image):
    """The picture is downloaded after the commit, so a worker can die between the write and its response."""
    fetch_image.side_effect = SystemExit(1)

    with pytest.raises(SystemExit):
        create_soup(client, token)
    retry = create_soup(client, token)

    assert retry.status_code == 201
    assert retry["Idempotent-Replayed"] == "true"
    assert retry.json()["id"] == Recipe.objects.get(user=user).pk


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("method, path", [
    ("post", "/api/v1/recipes/"), ("patch", "/api/v1/recipes/{id}/"), ("post", "/api/v1/recipes/import_json/"),
])
def test_a_downloaded_picture_is_in_the_first_response_and_in_its_replay(
    client, user, token, image_server, method, path
):
    recipe = Recipe.objects.create(user=user, title="Old")
    soup = {"title": "Soup", "image_url": "https://example.com/soup.jpg"}
    imports = "import" in path

    def write():
        return send(client, method, path.format(id=recipe.pk), token, [soup] if imports else soup)

    first, retry = write(), write()

    body = first.json()[0] if imports else first.json()
    assert "/media/recipes/downloaded/" in body["picture_url"]
    assert retry.json() == first.json()
    assert image_server.call_count == 1


def test_a_finished_response_is_replayed_for_weeks(client, token, shopping_list):
    add_milk(client, token, shopping_list)
    IdempotencyRecord.objects.update(created_at=timezone.now() - datetime.timedelta(days=29))

    retry = add_milk(client, token, shopping_list)

    assert retry["Idempotent-Replayed"] == "true"
    assert shopping_list.items.get().quantity == "1 l"


def test_a_server_error_is_not_stored_so_the_write_can_be_retried(client, token, shopping_list):
    def database_down(execute, sql, params, many, context):
        if sql.startswith('INSERT INTO "shopping_shoppingitem"'):
            raise OperationalError("the database went away")
        return execute(sql, params, many, context)

    client.raise_request_exception = False
    with connection.execute_wrapper(database_down):
        failed = add_milk(client, token, shopping_list)
    retry = add_milk(client, token, shopping_list)

    assert failed.status_code == 500
    assert retry.status_code == 200
    assert not retry.has_header("Idempotent-Replayed")
    assert list(shopping_list.items.values_list("name", "quantity")) == [("Milk", "1 l")]


@pytest.mark.parametrize("key", ["", "x" * 256, "schlüssel", "with space"])
def test_an_invalid_key_is_refused(client, token, shopping_list, key):
    response = add_milk(client, token, shopping_list, key=key)

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_idempotency_key"
    assert not shopping_list.items.exists()


def test_reads_ignore_the_key(client, token, shopping_list):
    first = send(client, "get", "/api/v1/shopping-lists/", token)
    ShoppingList.objects.create(user=shopping_list.user, title="New")
    second = send(client, "get", "/api/v1/shopping-lists/", token)

    assert len(second.json()) == len(first.json()) + 1
    assert not IdempotencyRecord.objects.exists()


def test_keys_older_than_30_days_are_forgotten(client, user, token, shopping_list):
    add_milk(client, token, shopping_list)
    IdempotencyRecord.objects.update(created_at=timezone.now() - datetime.timedelta(days=31))

    response = add_milk(client, token, shopping_list, key="another")

    assert list(IdempotencyRecord.objects.values_list("key", flat=True)) == ["another"]
    assert response.status_code == 200


def noise_png(width: int = 960, height: int = 920) -> bytes:
    """A PNG of random pixels: barely compressible, so it is a few megabytes."""
    buffer = io.BytesIO()
    Image.frombytes("RGB", (width, height), os.urandom(width * height * 3)).save(buffer, "PNG")
    return buffer.getvalue()


def test_a_large_picture_upload_with_a_key_is_stored_once(user, token):
    recipe = Recipe.objects.create(user=user, title="Soup")
    data = noise_png()
    assert 2_621_440 < len(data) < 5 * 1024 * 1024  # above Django's in-memory body limit, below the upload limit
    api = APIClient()
    api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_IDEMPOTENCY_KEY=KEY)

    def upload():
        return api.put(f"/api/v1/recipes/{recipe.pk}/image/", {"image": SimpleUploadedFile("big.png", data)},
                       format="multipart")

    first = upload()
    recipe.refresh_from_db()
    stored = recipe.image.name
    retry = upload()

    assert first.status_code == retry.status_code == 200
    assert retry["Idempotent-Replayed"] == "true"
    recipe.refresh_from_db()
    assert recipe.image.name == stored
