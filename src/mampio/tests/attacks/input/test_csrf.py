"""Cross-site request forgery: a foreign page makes the signed-in victim's browser send a request to Mampio. Every
write needs a CSRF token, on the web as in the API with a session, and a GET (an image on any page sends one) changes
nothing.

The URLs are read from the URLconf, so a view added later is attacked without changing this file.
"""

import json
from collections.abc import Callable

import pytest
from django.http import HttpResponse
from django.test import Client
from django.urls import reverse

from mampio.tests.attacks.access.requests import API_ATTACKS, WEB_ATTACKS, formset
from mampio.tests.attacks.helpers import PLANNED_DAY, Records, database_snapshot, routes, signed_in

pytestmark = pytest.mark.django_db

# Views that take a POST without Django's CSRF token, with the reason.
CSRF_EXEMPT = {
    "google_login_by_token": "Google's button posts from its own page; allauth compares Google's double-submit cookie",
    "apple_callback": "Apple posts the answer to a sign-in from its own page; allauth checks the state",
}
APP_API = "headless:app:"  # reads only the X-Session-Token header, never the browser's cookies; attacked below

ROUTES = list(routes())
WRITES = {"post", "put", "patch", "delete"}
WEB = [(route.name, method) for route in ROUTES if not route.csrf_exempt for method in route.methods if method in WRITES]
API = [(route.name, method) for route in ROUTES if route.path.startswith("api/")
       for method in route.methods if method in WRITES]
ARGUMENTS = {
    "mampio:planner-clear": {"day": PLANNED_DAY.isoformat()}, "meal-plan-detail": {"date": PLANNED_DAY.isoformat()},
    "account_confirm_email": {"key": "x"}, "account_reset_password_from_key": {"uidb36": "1", "key": "x"},
}


@pytest.fixture
def tricked_browser(victim) -> Client:
    """The victim's browser, signed in, on the attacker's page: its requests carry the cookies but no CSRF token."""
    return signed_in(victim.user, enforce_csrf_checks=True)


def forge(browser: Client, victim: Records, name: str, method: str, attacks: dict) -> HttpResponse:
    """Send the request to the victim's own record."""
    if attack := attacks.get((name, method)):
        return attack.send(browser, name, method, victim)
    return getattr(browser, method)(reverse(name, kwargs=ARGUMENTS.get(name)))


def test_only_the_justified_views_take_a_post_without_token():
    exempt = {route.name for route in ROUTES if route.csrf_exempt and not route.path.startswith("api/")
              and not route.name.startswith(APP_API)}

    assert exempt == set(CSRF_EXEMPT)


@pytest.mark.parametrize("name, method", [pair for pair in WEB if "/" not in pair[0]])
def test_a_forged_request_is_refused_by_every_page(tricked_browser, victim, gemini, name, method):
    before = database_snapshot()

    response = forge(tricked_browser, victim, name, method, WEB_ATTACKS)

    assert response.status_code == 403
    assert b"CSRF verification failed" in response.content
    assert database_snapshot() == before


@pytest.mark.parametrize("name, method", API)
def test_a_forged_request_with_the_session_is_refused_by_the_api(tricked_browser, victim, name, method):
    before = database_snapshot()

    response = forge(tricked_browser, victim, name, method, API_ATTACKS)

    assert response.status_code == 403
    assert "CSRF" in response.json()["detail"]
    assert database_snapshot() == before


# What the forms of the pages without an ID post; WEB_ATTACKS has the others.
FORMS: dict[str, Callable[[Records], dict]] = {
    "mampio:account-delete": lambda victim: {"confirmation": "test-password"},
    "mampio:articles": lambda victim: {"name": "forged"},
    "mampio:create": lambda victim: {"title": "forged", "date": "2027-01-06"},
    "mampio:departments": lambda victim: formset("departments", {"id": victim.department.pk, "name": "forged"}),
    "mampio:import-json": lambda victim: {"json_data": '[{"title": "forged"}]'},
    "mampio:list-reorder": lambda victim: {"list_ids": [victim.shopping_list.pk]},
    "mampio:planner-add-to-list": lambda victim: {"title": "forged", "week_start": PLANNED_DAY.isoformat()},
    "mampio:planner-assign": lambda victim: {"date": "2027-01-07", "meal": "lunch", "recipe": victim.recipe.pk},
    "mampio:planner-clear": lambda victim: {},
    "mampio:recipe-create": lambda victim: {"title": "forged"},
    "mampio:recipe-reorder": lambda victim: {"recipe_ids": [victim.recipe.pk]},
    "mampio:settings": lambda victim: {"meals": "lunch"},
    "mampio:settings-api-token": lambda victim: {"action": "create"},
    "mampio:settings-name": lambda victim: {"name": "forged"},
}
NOTHING_TO_FORGE = {
    "mampio:export-json": "writes nothing", "mampio:passkey-create": "needs a credential made for the session",
}
POSTS = [route.name for route in ROUTES if route.name.startswith("mampio:") and "post" in route.methods
         and route.name not in NOTHING_TO_FORGE]


@pytest.mark.parametrize("name", POSTS)
def test_a_get_with_the_data_of_the_form_changes_nothing(tricked_browser, victim, gemini, name):
    if attack := WEB_ATTACKS.get((name, "post")):
        url, data = attack.url(name, victim), attack.data(victim)
    else:
        url, data = reverse(name, kwargs=ARGUMENTS.get(name)), FORMS[name](victim)
    before = database_snapshot()

    tricked_browser.get(url, data)

    assert database_snapshot() == before
    assert gemini.requests == []


@pytest.mark.parametrize("path, method, body, status", [
    ("account/password/change", "post", {"current_password": "test-password", "new_password": "Ev1l-Pa55word!"}, 401),
    ("account/email", "post", {"email": "mallory@evil.example"}, 409),  # 409: no sign-up waits for an address
    ("auth/session", "get", {}, 401),
])
def test_the_apps_sign_in_api_ignores_the_browsers_session(tricked_browser, victim, path, method, body, status):
    before = database_snapshot()

    response = tricked_browser.generic(
        method.upper(), f"/_allauth/app/v1/{path}", json.dumps(body), content_type="application/json"
    )

    assert response.status_code == status
    assert victim.user.email not in response.content.decode()
    assert database_snapshot() == before
