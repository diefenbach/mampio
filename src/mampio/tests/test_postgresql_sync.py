"""On PostgreSQL, with real commits: tombstones and deleting an account, one idempotency key sent twice at once, and
deleting expired sync data while a request holds some of it."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import close_old_connections, connection, connections, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import DeviceToken
from mampio.models import MealPlanEntry, Tombstone
from mampio.services import (
    create_item,
    create_recipe,
    create_shopping_list,
    delete_account,
    delete_owned_shopping_list,
    set_meal_plan_recipe,
)

pytestmark = [pytest.mark.django_db(transaction=True)]


def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL's deferred foreign keys and concurrent transactions")


def filled_account(email: str):
    user = get_user_model().objects.create_user(email)
    shopping_list = create_shopping_list(user, title="Week", date=date.today())
    create_item(shopping_list, name="Milk")
    create_item(shopping_list, name="Bread")
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Leek"}])
    set_meal_plan_recipe(user, date.today(), recipe, MealPlanEntry.Meal.DINNER)
    return user, shopping_list


def test_deleting_an_account_commits_and_leaves_no_tombstones():
    postgres_only()
    user, _list = filled_account("gone@example.com")

    delete_account(user)

    assert not get_user_model().objects.filter(email="gone@example.com").exists()
    assert not Tombstone.objects.exists()


def test_deleting_a_list_commits_tombstones_for_it_and_its_items():
    postgres_only()
    user, shopping_list = filled_account("lists@example.com")

    delete_owned_shopping_list(user, list_id=shopping_list.pk)

    assert sorted(Tombstone.objects.filter(user=user).values_list("type", flat=True)) == [
        "shopping_item", "shopping_item", "shopping_list"
    ]


def test_one_key_sent_twice_at_once_adds_the_item_once():
    postgres_only()
    user, shopping_list = filled_account("twice@example.com")
    token = DeviceToken.issue(user)
    barrier = Barrier(2)

    def add() -> tuple[int, bool]:
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            response = Client().post(
                f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/", json.dumps({"name": "Eggs", "quantity": "6"}),
                content_type="application/json",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "same-key"},
            )
            return response.status_code, response.has_header("Idempotent-Replayed")
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = sorted(future.result(timeout=20) for future in [pool.submit(add), pool.submit(add)])

    assert answers == [(200, False), (200, True)]
    assert shopping_list.items.get(name="Eggs").quantity == "6"


def test_a_request_whose_connection_dies_after_the_write_is_carried_out_once():
    """A killed worker takes its connection along: PostgreSQL must undo the write together with the key."""
    postgres_only()
    user, shopping_list = filled_account("killed@example.com")
    token = DeviceToken.issue(user)

    def add():
        return Client().post(
            f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/", json.dumps({"name": "Eggs", "quantity": "6"}),
            content_type="application/json",
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "killed-key"},
        )

    def killed_worker() -> None:
        close_old_connections()

        def kill(execute, sql, params, many, context):
            if not sql.startswith('UPDATE "shopping_idempotencyrecord"'):
                return execute(sql, params, many, context)
            killer = connection.copy(alias="killer")
            try:
                with killer.cursor() as cursor:
                    cursor.execute("SELECT pg_terminate_backend(%s, 5000)", [connection.connection.info.backend_pid])
            finally:
                killer.close()
            raise SystemExit(1)

        try:
            with connection.execute_wrapper(kill):
                add()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(SystemExit):
            pool.submit(killed_worker).result(timeout=20)
    assert not shopping_list.items.filter(name="Eggs").exists()

    retry = add()

    assert retry.status_code == 200
    assert not retry.has_header("Idempotent-Replayed")
    assert shopping_list.items.get(name="Eggs").quantity == "6"


def test_deleting_expired_sync_data_does_not_wait_for_a_request_that_holds_some_of_it():
    """Waiting while it holds rows itself could deadlock with a request that deletes its user's expired records."""
    postgres_only()
    user, _list = filled_account("nightly@example.com")
    held, free = Tombstone.objects.bulk_create(
        Tombstone(user=user, type=Tombstone.Type.ARTICLE, object_id=number, deleted_at=timezone.now() - timedelta(days=91))
        for number in (1, 2)
    )

    def command() -> None:
        close_old_connections()
        try:
            call_command("delete_expired_sync_data")
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool, transaction.atomic():
        Tombstone.objects.select_for_update().get(pk=held.pk)
        pool.submit(command).result(timeout=10)

    assert Tombstone.objects.filter(pk__in=[held.pk, free.pk]).get() == held
