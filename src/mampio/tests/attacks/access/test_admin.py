"""The Django admin shows the records of all users and is for the operator only. An anonymous visitor and an ordinary
user request every URL of it, with the IDs of records that exist. They are sent to the admin's login, see none of the
records, and change nothing.

The URLs are read from the admin's URLconf, so a newly registered model is attacked without changing this file.
"""

from collections.abc import Iterator

import pytest
from django.contrib import admin
from django.contrib.admin.templatetags.admin_urls import admin_urlname
from django.contrib.contenttypes.models import ContentType
from django.test import Client
from django.urls import URLResolver, resolve, reverse

from accounts.models import User
from mampio.models import Recipe
from mampio.tests.attacks.helpers import Records, assert_no_leak, database_snapshot

pytestmark = pytest.mark.django_db

# The admin's pages that everyone may open.
PUBLIC = {"admin:login": "the login itself", "admin:logout": "ends the visitor's own session"}


def admin_urls(patterns: list | None = None) -> Iterator[tuple[str, tuple[str, ...]]]:
    """Yield the name and the names of the arguments of every URL of the admin."""
    for pattern in admin.site.get_urls() if patterns is None else patterns:
        if isinstance(pattern, URLResolver):
            yield from admin_urls(pattern.url_patterns)
        elif pattern.name:
            yield f"admin:{pattern.name}", tuple(pattern.pattern.regex.groupindex)


def admin_paths() -> list[str]:
    """The path of every admin URL that is not public, with the ID of the newest record of its model."""
    newest = {
        f"admin:{model._meta.app_label}_{model._meta.model_name}": model._default_manager.order_by("-pk").first()
        for model in admin.site._registry
    }
    paths = []
    for name, arguments in admin_urls():
        if name in PUBLIC:
            continue
        record = newest.get(name.rpartition("_")[0])
        pk = str(record.pk) if record else "1"
        values = {"app_label": Recipe._meta.app_label, "object_id": pk, "id": pk,
                  "content_type_id": str(ContentType.objects.get_for_model(Recipe).pk)}
        paths.append(reverse(name, kwargs={argument: values[argument] for argument in arguments}))
    return paths


def recipe_page(victim: Records) -> str:
    """The admin's page of the victim's recipe."""
    return reverse(admin_urlname(Recipe._meta, "change"), args=[victim.recipe.pk])


@pytest.mark.parametrize("visitor", ["anonymous", "ordinary user"])
def test_every_admin_page_sends_others_to_the_login(client, attacker_client, victim, visitor):
    browser = client if visitor == "anonymous" else attacker_client
    paths = admin_paths()
    assert recipe_page(victim) in paths
    before = database_snapshot()

    for path in paths:
        for method, data in (("get", {}), ("post", {"post": "yes", "title": "hacked"})):
            response = getattr(browser, method)(path, data)

            assert response.status_code == 302, f"{method} {path}"
            assert resolve(response["Location"].partition("?")[0]).view_name == "admin:login", f"{method} {path}"
            assert_no_leak(response, victim)
    assert database_snapshot() == before


def test_the_operator_sees_what_the_others_do_not(victim):
    """Control: the page exists and shows the record."""
    operator = Client()
    operator.force_login(User.objects.create_superuser("operator@example.com", "pw"))

    response = operator.get(recipe_page(victim))

    assert response.status_code == 200
    assert victim.word in response.content.decode()


def test_the_admin_login_refuses_an_ordinary_user(client, victim):
    response = client.post(reverse("admin:login"), {"username": victim.user.email, "password": "test-password"})

    assert response.status_code == 200
    assert "_auth_user_id" not in client.session
