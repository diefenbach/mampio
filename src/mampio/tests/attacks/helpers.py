"""Helpers of the attack tests that are not fixtures: the records of a person, the routes of the URLconf, and what an
attack must leave as it was."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace

from allauth.account.internal.flows.login import record_authentication
from allauth.mfa.models import Authenticator
from django.apps import apps
from django.contrib.sessions.models import Session
from django.core.files.base import ContentFile
from django.http import HttpResponse
from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.authtoken.models import Token

from accounts.models import DeviceToken, User
from mampio.models import Article, Department, MealPlanEntry, Recipe, ShoppingItem, ShoppingList
from mampio.services import create_recipe
from mampio.tests.gemini import png

PLANNED_DAY = date(2027, 1, 6)
HTMX = {"HX-Request": "true"}


@dataclass
class Records:
    """A user with one record of every kind. `word` is in every text of them, so a leak can be searched for."""

    word: str
    user: User
    token: Token
    shopping_list: ShoppingList
    item: ShoppingItem
    completed_item: ShoppingItem
    article: Article
    department: Department
    recipe: Recipe
    meal: MealPlanEntry
    device: DeviceToken
    passkey: Authenticator


def create_records(user: User, word: str) -> Records:
    """Create one record of every kind for the user, with `word` in every text."""
    department = user.departments.create(code=word.lower(), name=f"{word} shelf", position=99)
    shopping_list = ShoppingList.objects.create(user=user, title=f"{word} list", date=PLANNED_DAY)
    item = shopping_list.items.create(name=f"{word} item", quantity="1", department=department, position=1)
    completed = shopping_list.items.create(name=f"{word} done", checked=True, position=2)
    recipe = create_recipe(
        user, title=f"{word} recipe", description=f"{word} description",
        ingredients=[{"name": f"{word} ingredient", "quantity": "1 kg"}], steps=[{"text": f"{word} step"}],
    )
    recipe.image.save(f"{word}.png", ContentFile(png((8, 6))), save=False)
    recipe.image_ai_generated = True  # so that its owner may generate another one
    recipe.save()
    return Records(
        word=word,
        user=user,
        token=Token.objects.create(user=user),
        shopping_list=shopping_list,
        item=item,
        completed_item=completed,
        article=user.articles.create(name=f"{word} article", department=department),
        department=department,
        recipe=recipe,
        meal=user.meal_plan_entries.create(date=PLANNED_DAY, meal=MealPlanEntry.Meal.DINNER, recipe=recipe),
        device=DeviceToken.objects.create(user=user, key_hash=DeviceToken.hash_key(word), name=f"{word} phone"),
        passkey=Authenticator.objects.create(
            user=user, type=Authenticator.Type.WEBAUTHN, data={"name": f"{word} passkey"}
        ),
    )


def database_snapshot() -> dict[str, list[dict]]:
    """Every row of every table, except the sessions, which a request may create or change freely."""
    return {
        model._meta.label: list(model._default_manager.order_by("pk").values())
        for model in apps.get_models()
        if model is not Session
    }


def assert_no_leak(response: HttpResponse, victim: Records) -> None:
    """The answer, with its redirect target, names neither the victim's records nor their email address."""
    text = (response.content.decode(errors="replace") + response.headers.get("Location", "")).lower()
    assert victim.word.lower() not in text
    assert victim.user.email not in text


def signed_in(user: User, **options: bool) -> Client:
    """A browser signed in as the user a moment ago, so that no page asks to confirm access first."""
    client = Client(**options)
    client.force_login(user)
    session = client.session
    record_authentication(SimpleNamespace(session=session), user, method="password", email=user.email)
    session.save()
    return client


@dataclass(frozen=True)
class Route:
    """One named URL of the project with the HTTP methods its view answers."""

    name: str
    path: str
    params: tuple[str, ...]
    methods: tuple[str, ...]
    csrf_exempt: bool


def _methods(callback) -> tuple[str, ...]:
    """The methods the view behind a URL handles; get and post when it does not say."""
    if actions := getattr(callback, "actions", None):  # a DRF viewset
        return tuple(sorted(set(actions) - {"head"}))
    view = getattr(callback, "view_class", None) or getattr(callback, "cls", None)
    if view is None:
        return ("get", "post")
    return tuple(m for m in view.http_method_names if m not in {"head", "options"} and hasattr(view, m))


def routes(resolver: URLResolver | None = None, path: str = "", namespace: str = "", params: tuple = ()) -> Iterator[Route]:
    """Yield every URL of the project except the admin's, which test_admin.py walks, and DRF's `.json` spellings of
    the API's URLs, which reach the same views."""
    for pattern in (resolver or get_resolver()).url_patterns:
        found = (*params, *pattern.pattern.regex.groupindex)
        full_path = path + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            if pattern.namespace != "admin":
                prefix = f"{namespace}{pattern.namespace}:" if pattern.namespace else namespace
                yield from routes(pattern, full_path, prefix, found)
        elif isinstance(pattern, URLPattern) and "format" not in found:
            yield Route(
                name=namespace + (pattern.name or full_path), path=full_path, params=found,
                methods=_methods(pattern.callback), csrf_exempt=getattr(pattern.callback, "csrf_exempt", False),
            )


def tool_error(result: dict) -> dict:
    """The error an MCP tool answered with, as `{"code", "message"}`; fails when the tool succeeded or crashed."""
    assert result["isError"] is True, result
    text = result["content"][0]["text"]
    found = re.search(r"\{.*\}", text, re.DOTALL)
    assert found, f"not a refusal of Mampio: {text}"
    return json.loads(found[0])
