"""Single-row catalog edits on PostgreSQL lock the user's catalog in one order and cannot deadlock."""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection, connections, transaction

from mampio.models import Article, Department
from mampio.services import update_owned_article, update_owned_department

pytestmark = [pytest.mark.django_db(transaction=True)]


def waiting_on_locks() -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_stat_clear_snapshot()")
        cursor.execute("SELECT count(*) FROM pg_stat_activity "
                       "WHERE datname = current_database() AND wait_event_type = 'Lock'")
        return cursor.fetchone()[0]


def run_two_edits_behind_held_lock(hold: Callable[[], None], edits: list[Callable[[], None]]) -> None:
    """Hold a row lock until both edits wait behind it, then release it and let them race.

    On the old code each edit already holds its own row when it queues for the catalog, so after the release
    one edit waits for the other's row while the other waits for its own: PostgreSQL reports a deadlock.
    """
    held, release = Event(), Event()

    def blocker() -> None:
        close_old_connections()
        try:
            with transaction.atomic():
                hold()
                held.set()
                release.wait(timeout=20)
        finally:
            connections.close_all()

    def edit(change: Callable[[], None]) -> None:
        close_old_connections()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '10s'")
            change()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=3) as pool:
        holder = pool.submit(blocker)
        assert held.wait(timeout=10)
        futures = [pool.submit(edit, change) for change in edits]
        deadline = time.monotonic() + 10
        while waiting_on_locks() < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        release.set()
        holder.result(timeout=20)
        for future in futures:
            future.result(timeout=20)


def test_concurrent_single_article_edits_do_not_deadlock():
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locks")
    user = get_user_model().objects.create_user("article-locks@example.com")
    first, second, third = (Article.objects.create(user=user, name=name) for name in ("Apple", "Bread", "Milk"))

    run_two_edits_behind_held_lock(
        lambda: list(Article.objects.select_for_update().filter(pk=first.pk)),
        [lambda: update_owned_article(user, article_id=second.pk, changes={"name": "Brown bread"}),
         lambda: update_owned_article(user, article_id=third.pk, changes={"name": "Oat milk"})],
    )

    assert list(user.articles.order_by("pk").values_list("name", flat=True)) == ["Apple", "Brown bread", "Oat milk"]


def test_concurrent_single_department_edits_do_not_deadlock():
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locks")
    user = get_user_model().objects.create_user("department-locks@example.com")
    user.departments.all().delete()
    first, second, third = (Department.objects.create(user=user, code=code, name=code.title(), position=position)
                            for position, code in enumerate(("aisle-a", "aisle-b", "aisle-c"), start=1))

    run_two_edits_behind_held_lock(
        lambda: list(Department.objects.select_for_update().filter(pk=first.pk)),
        [lambda: update_owned_department(user, department_id=second.pk, changes={"name": "Bakery"}),
         lambda: update_owned_department(user, department_id=third.pk, changes={"name": "Dairy"})],
    )

    assert list(user.departments.order_by("pk").values_list("name", flat=True)) == ["Aisle-A", "Bakery", "Dairy"]
