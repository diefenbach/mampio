"""Concurrent writes on PostgreSQL keep quantities, uniqueness, and partial updates intact."""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier, BrokenBarrierError

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections, transaction
from django.db.models.query import QuerySet

from mampio import models
from mampio.models import Article, Recipe, ShoppingItem, ShoppingList
from mampio.services import (
    add_item_to_owned_list,
    add_recipe_to_owned_list,
    create_item,
    create_recipe,
    create_shopping_list,
    import_shopping_lists,
    remember_article,
)

pytestmark = [pytest.mark.django_db(transaction=True)]


def postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locks and varchar constraints")


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("same_list", [False, True])
def test_simultaneous_additions_preserve_quantities_and_article_uniqueness(existing, same_list):
    postgres_only()
    user = get_user_model().objects.create_user("concurrent@example.com")
    lists = [create_shopping_list(user, title=str(i), date=date.today()) for i in range(2)]
    if existing:
        for shopping_list in lists:
            create_item(shopping_list, name="Milk", quantity="1 l")
    barrier = Barrier(2)

    def add(index):
        close_old_connections()
        try:
            target = ShoppingList.objects.get(pk=lists[0 if same_list else index].pk)
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            barrier.wait(timeout=10)
            create_item(target, name="Milk", quantity="1 l")
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(add, index) for index in range(2)]
        for future in futures:
            future.result(timeout=20)
    assert Article.objects.filter(user=user, name__iexact="Milk").count() == 1
    if same_list:
        assert lists[0].items.count() == 1
        assert lists[0].items.get().quantity == ("3 l" if existing else "2 l")
    else:
        for shopping_list in lists:
            assert shopping_list.items.count() == 1
            assert shopping_list.items.get().quantity == ("2 l" if existing else "1 l")


def test_postgres_quantity_overflow_is_validation_error_and_rolls_back():
    postgres_only()
    user = get_user_model().objects.create_user("quantity-limit@example.com")
    shopping_list = create_shopping_list(user, title="Test", date=date.today())
    item = create_item(shopping_list, name="Milk", quantity="1 " + "a" * 98)
    with pytest.raises(ValueError, match="100"):
        create_item(shopping_list, name="Milk", quantity="1 " + "b" * 98)
    item.refresh_from_db()
    assert item.quantity == "1 " + "a" * 98
    assert ShoppingItem.objects.count() == 1
    item.full_clean()


def test_simultaneous_recipe_partial_updates_preserve_both_changes():
    from mampio.services import create_recipe, update_owned_recipe

    postgres_only()
    user = get_user_model().objects.create_user("recipe-race@example.com")
    recipe = create_recipe(user, title="Soup", calories=100)
    barrier = Barrier(2)

    def update(changes):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            barrier.wait(timeout=10)
            update_owned_recipe(user, recipe_id=recipe.pk, changes=changes)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(update, {"title": "Dinner"}), pool.submit(update, {"fat": 65})]
        for future in futures:
            future.result(timeout=20)
    recipe.refresh_from_db()
    assert recipe.title == "Dinner" and recipe.fat == 65 and recipe.calories == 100


def test_simultaneous_first_article_creation_recovers_unique_conflict(monkeypatch):
    postgres_only()
    user = get_user_model().objects.create_user("article-race@example.com")
    barrier = Barrier(2)
    original = QuerySet.create

    def synchronized_create(queryset, **kwargs):
        if queryset.model is Article:
            barrier.wait(timeout=10)
        return original(queryset, **kwargs)

    monkeypatch.setattr(QuerySet, "create", synchronized_create)

    def remember():
        close_old_connections()
        try:
            return remember_article(user, "Milk").pk
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(remember) for _ in range(2)]
        ids = [future.result(timeout=20) for future in futures]
    assert ids[0] == ids[1]
    assert Article.objects.filter(user=user).count() == 1


@pytest.mark.parametrize("model", [ShoppingList, Recipe])
def test_simultaneous_first_records_get_distinct_positions(monkeypatch, model):
    """Two creates for a user with no records yet must not both take position 1: with no row to lock,
    the shift alone does not serialise them.
    """
    postgres_only()
    user = get_user_model().objects.create_user("position-race@example.com")
    barrier = Barrier(2)
    original = models._place_new_record_first

    def place_then_wait(instance):
        original(instance)
        # Hold both transactions between the shift and the insert. With the fix the second one
        # blocks inside the shift instead, so the wait times out and the first one carries on.
        try:
            barrier.wait(timeout=3)
        except BrokenBarrierError:
            pass

    monkeypatch.setattr(models, "_place_new_record_first", place_then_wait)

    def create(index):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            if model is ShoppingList:
                create_shopping_list(user, title=str(index), date=date.today())
            else:
                create_recipe(user, title=str(index))
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(create, index) for index in range(2)]
        for future in futures:
            future.result(timeout=20)
    positions = sorted(model.objects.filter(user=user).values_list("position", flat=True))
    assert positions == [1, 2]


def test_import_and_simultaneous_create_get_distinct_positions():
    """An import must take the same owner lock as a single create. Otherwise neither sees the other's
    uncommitted row while shifting, and both store a record at position 1. Recipe imports use the same lock.
    """
    postgres_only()
    user = get_user_model().objects.create_user("import-race@example.com")
    barrier = Barrier(2)

    def write(kind):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            with transaction.atomic():
                if kind == "import":
                    import_shopping_lists(user, [{"title": "imported", "date": date.today()}])
                else:
                    create_shopping_list(user, title="created", date=date.today())
                # Keep the transaction open until the other writer has written too. With the owner
                # lock the other one blocks instead, so the wait times out and this one commits.
                try:
                    barrier.wait(timeout=3)
                except BrokenBarrierError:
                    pass
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(write, kind) for kind in ("import", "create")]
        for future in futures:
            future.result(timeout=20)
    positions = sorted(ShoppingList.objects.filter(user=user).values_list("position", flat=True))
    assert positions == [1, 2]


@pytest.mark.parametrize("list_title", ["", "Party"])
def test_simultaneous_additions_without_a_list_share_one_new_list(list_title):
    """An assistant adds several things at once on the first use of a day; its tools run in parallel threads."""
    postgres_only()
    user = get_user_model().objects.create_user("today-race@example.com")
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Leek"}])
    barrier = Barrier(4)

    def add(name):
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            barrier.wait(timeout=10)
            if name == "Leek":
                add_recipe_to_owned_list(user, recipe_id=recipe.pk, list_title=list_title)
            else:
                add_item_to_owned_list(user, name=name, list_title=list_title)
        finally:
            connections.close_all()

    names = ["Bread", "Eggs", "Leek", "Milk"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for future in [pool.submit(add, name) for name in names]:
            future.result(timeout=20)
    shopping_list = ShoppingList.objects.get(user=user)
    assert sorted(shopping_list.items.values_list("name", flat=True)) == names


def test_adding_to_todays_list_does_not_deadlock_with_another_addition_to_it():
    """The owner lock must not block the foreign key check of a new article: the other writer already holds the
    list, which the holder of the owner lock wants next.
    """
    postgres_only()
    user = get_user_model().objects.create_user("today-deadlock@example.com")
    shopping_list = create_shopping_list(user, title="Today")

    def add_to_today():
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            add_item_to_owned_list(user, name="Milk")
        finally:
            connections.close_all()

    def waiting_on_locks() -> int:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_stat_clear_snapshot()")
            cursor.execute("SELECT count(*) FROM pg_stat_activity "
                           "WHERE datname = current_database() AND wait_event_type = 'Lock'")
            return cursor.fetchone()[0]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            ShoppingList.objects.select_for_update().get(pk=shopping_list.pk)
            other = pool.submit(add_to_today)
            deadline = time.monotonic() + 10
            while not waiting_on_locks() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert waiting_on_locks() == 1
            create_item(shopping_list, name="Bread")
        other.result(timeout=20)
    assert sorted(shopping_list.items.values_list("name", flat=True)) == ["Bread", "Milk"]


def test_persistent_connection_recovers_after_backend_termination():
    from project.settings.base import postgres_database_from_environment

    postgres_only()
    recovered = connection.copy(alias="recovery_test")
    terminator = connection.copy(alias="termination_test")
    recovered.settings_dict.update({
        "CONN_MAX_AGE": 600,
        "CONN_HEALTH_CHECKS": postgres_database_from_environment()["CONN_HEALTH_CHECKS"],
    })
    try:
        with recovered.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            original_pid = cursor.fetchone()[0]
        # Terminate only the connection created by this test, not application connections.
        with terminator.cursor() as cursor:
            cursor.execute("SELECT pg_terminate_backend(%s)", [original_pid])
            assert cursor.fetchone()[0] is True
        # Django runs this at request boundaries before reusing a persistent connection.
        recovered.close_if_unusable_or_obsolete()
        with recovered.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid(), 1")
            new_pid, result = cursor.fetchone()
        assert new_pid != original_pid
        assert result == 1
    finally:
        recovered.close()
        terminator.close()
