"""On PostgreSQL, with real commits: tombstones and deleting an account, and one idempotency key sent twice at once."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections
from django.test import Client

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

    def add() -> int:
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            response = Client().post(
                f"/api/v1/shopping-lists/{shopping_list.pk}/add-item/", json.dumps({"name": "Eggs", "quantity": "6"}),
                content_type="application/json",
                headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "same-key"},
            )
            return response.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(future.result(timeout=20) for future in [pool.submit(add), pool.submit(add)])

    assert statuses in ([200, 200], [200, 409])
    assert shopping_list.items.get(name="Eggs").quantity == "6"
