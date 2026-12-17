"""Idempotency keys on API writes (docs/sync.md): a retried write with the same key is answered from the first
response instead of being carried out again."""

import datetime
import json

import pytest
from django.db import OperationalError, connection
from django.utils import timezone

from accounts.models import DeviceToken
from mampio.models import IdempotencyRecord, ShoppingList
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


def test_a_request_still_running_with_the_key_answers_409(client, user, token, shopping_list):
    IdempotencyRecord.objects.create(user=user, key=KEY, fingerprint="0" * 64)

    response = add_milk(client, token, shopping_list)

    assert response.status_code == 409
    assert response.json()["code"] == "idempotency_in_progress"
    assert not shopping_list.items.exists()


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
