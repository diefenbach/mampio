"""The nightly command `delete_expired_sync_data` (docs/sync.md): stored responses and tombstones past their retention
go for every user, and a device that was away for longer than that still ends up with the right data."""

import datetime
import json

import pytest
from django.core.management import call_command
from django.utils import timezone

from accounts.models import DeviceToken
from mampio.models import IdempotencyRecord, Tombstone
from mampio.services import create_item, create_shopping_list, delete_owned_shopping_list

pytestmark = pytest.mark.django_db

SYNC_URL = "/api/v1/sync/changes/"


def ago(**kwargs: float) -> datetime.datetime:
    return timezone.now() - datetime.timedelta(**kwargs)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def add_item(client, token: str, shopping_list, name: str, key: str):
    response = client.post(
        f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/",
        json.dumps({"name": name}),
        content_type="application/json",
        headers={**auth(token), "Idempotency-Key": key},
    )
    assert response.status_code == 200, response.content
    return response


def cursor_from(client, token: str, moment: datetime.datetime, mocker) -> str:
    """Sync at an earlier moment and return the cursor the server gave out then."""
    clock = mocker.patch("django.utils.timezone.now", return_value=moment)
    cursor = client.get(SYNC_URL, headers=auth(token)).json()["cursor"]
    mocker.stop(clock)
    return cursor


def test_stored_responses_older_than_30_days_go_for_every_user(client, user, other_user, capsys):
    for owner in (user, other_user):
        token, shopping_list = DeviceToken.issue(owner), create_shopping_list(owner, title="Week")
        add_item(client, token, shopping_list, "Secret cake", f"old-{owner.pk}")
        add_item(client, token, shopping_list, "Milk", f"recent-{owner.pk}")
    IdempotencyRecord.objects.filter(key__startswith="old-").update(created_at=ago(days=31))
    IdempotencyRecord.objects.filter(key__startswith="recent-").update(created_at=ago(days=29))

    call_command("delete_expired_sync_data")

    assert set(IdempotencyRecord.objects.values_list("key", flat=True)) == {
        f"recent-{user.pk}", f"recent-{other_user.pk}"
    }
    assert capsys.readouterr().out == "Deleted 2 stored response(s) and 0 tombstone(s).\n"


def test_tombstones_older_than_90_days_go_for_every_user(user, other_user, capsys):
    kept = set()
    for owner in (user, other_user):
        old, recent = create_shopping_list(owner, title="Old"), create_shopping_list(owner, title="Recent")
        old_id, recent_id = old.pk, recent.pk
        for list_id, days in ((old_id, 91), (recent_id, 89)):
            delete_owned_shopping_list(owner, list_id=list_id)
            Tombstone.objects.filter(object_id=list_id).update(deleted_at=ago(days=days))
        kept.add(recent_id)

    call_command("delete_expired_sync_data")

    assert set(Tombstone.objects.values_list("object_id", flat=True)) == kept
    assert capsys.readouterr().out == "Deleted 0 stored response(s) and 2 tombstone(s).\n"


def test_more_records_than_one_batch_are_all_deleted(user, mocker):
    mocker.patch("mampio.services.EXPIRED_BATCH", 2)
    Tombstone.objects.bulk_create(
        Tombstone(user=user, type=Tombstone.Type.ARTICLE, object_id=number, deleted_at=ago(days=91))
        for number in range(5)
    )

    call_command("delete_expired_sync_data")

    assert not Tombstone.objects.exists()


def test_a_device_away_for_longer_than_90_days_must_sync_everything_again(client, user, mocker):
    token, shopping_list = DeviceToken.issue(user), create_shopping_list(user, title="Week")
    gone, kept = create_item(shopping_list, name="Milk").pk, create_item(shopping_list, name="Bread").pk
    cursor = cursor_from(client, token, ago(days=100), mocker)
    client.delete(f"/api/v1/shopping-items/{gone}/", headers=auth(token))
    Tombstone.objects.update(deleted_at=ago(days=95))

    call_command("delete_expired_sync_data")
    assert not Tombstone.objects.exists()
    refused = client.get(SYNC_URL, {"since": cursor}, headers=auth(token))
    again = client.get(SYNC_URL, headers=auth(token)).json()

    # Without the 410 the device would keep the deleted item for good: nothing names it any more.
    assert (refused.status_code, refused.json()["code"]) == (410, "cursor_expired")
    assert again["full"] is True
    assert [item["id"] for item in again["shopping_items"]] == [kept]


def test_the_oldest_accepted_cursor_still_gets_every_deletion(client, user, mocker):
    """The feed reaches one minute further back than the cursor, so tombstones must outlive 90 days by that minute."""
    token, shopping_list = DeviceToken.issue(user), create_shopping_list(user, title="Week")
    item = create_item(shopping_list, name="Milk").pk
    client.delete(f"/api/v1/shopping-items/{item}/", headers=auth(token))
    moment = ago(days=90) + datetime.timedelta(seconds=20)
    cursor = cursor_from(client, token, moment, mocker)
    Tombstone.objects.update(deleted_at=moment - datetime.timedelta(seconds=30))

    call_command("delete_expired_sync_data")
    response = client.get(SYNC_URL, {"since": cursor}, headers=auth(token))

    assert response.status_code == 200
    assert [record["id"] for record in response.json()["deleted"]] == [item]
