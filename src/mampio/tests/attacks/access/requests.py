"""The requests an attacker sends to every web URL and API endpoint that takes an ID, used by several attack tests.

Each request is built from `target`, whose record the URL names, so the same request from the target themselves proves
that it is valid and does something.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import Client
from django.test.client import MULTIPART_CONTENT, encode_multipart, BOUNDARY
from django.urls import reverse

from mampio.tests.attacks.helpers import PLANNED_DAY, Records
from mampio.tests.gemini import png

URL_ARGUMENTS: dict[str, Callable[[Records], int]] = {
    "recipe": lambda target: target.recipe.pk,
    "list": lambda target: target.shopping_list.pk,
    "item": lambda target: target.item.pk,
    "article": lambda target: target.article.pk,
    "department": lambda target: target.department.pk,
    "device": lambda target: target.device.pk,
    "passkey": lambda target: target.passkey.pk,
}


@dataclass(frozen=True)
class Attack:
    """One request: the kind of record each URL argument names, and the data to send (as a form or as JSON)."""

    kwargs: dict[str, str]
    data: Callable[[Records], dict] = lambda target: {}
    as_json: bool = False

    def url(self, name: str, target: Records) -> str:
        """The URL `name` with the IDs of the target's records."""
        return reverse(name, kwargs={key: URL_ARGUMENTS[kind](target) for key, kind in self.kwargs.items()})

    def send(self, client: Client, name: str, method: str, target: Records, **headers: str) -> HttpResponse:
        """Send the request to the target's record."""
        url, data = self.url(name, target), self.data(target)
        if method == "get":
            return client.get(url, headers=headers)
        if self.as_json:
            return getattr(client, method)(url, json.dumps(data), content_type="application/json", headers=headers)
        if method == "post":
            return client.post(url, data, headers=headers)
        body = encode_multipart(BOUNDARY, data)
        return getattr(client, method)(url, body, content_type=MULTIPART_CONTENT, headers=headers)


def formset(prefix: str, *lines: dict[str, object]) -> dict[str, object]:
    """The posted fields of an editor's formset whose lines all exist already."""
    fields: dict[str, object] = {f"{prefix}-TOTAL_FORMS": len(lines), f"{prefix}-INITIAL_FORMS": len(lines)}
    for number, line in enumerate(lines):
        fields |= {f"{prefix}-{number}-{name}": value for name, value in line.items()}
    return fields


def list_editor(target: Records) -> dict:
    """The list editor as the browser posts it, with every text changed."""
    items = [{"id": item.pk, "name": "hacked", "quantity": "9", "ORDER": number}
             for number, item in enumerate([target.item, target.completed_item], start=1)]
    return {"title": "hacked", "icon": "cake", "date": PLANNED_DAY.isoformat(), **formset("items", *items)}


def recipe_editor(target: Records) -> dict:
    """The recipe editor as the browser posts it, with every text changed."""
    ingredient, step = target.recipe.ingredients.get(), target.recipe.steps.get()
    return {
        "title": "hacked", "description": "hacked",
        **formset("ingredients", {"id": ingredient.pk, "name": "hacked", "quantity": "9", "ORDER": 1}),
        **formset("steps", {"id": step.pk, "text": "hacked", "ORDER": 1}),
    }


RECIPE = {"pk": "recipe"}
LIST = {"pk": "list"}
LIST_OF_ITEMS = {"list_pk": "list"}
ARTICLE = {"pk": "article"}
PASSKEY = {"pk": "passkey"}

# Every web URL with an ID, by name and method. test_web.py fails for one that is missing here.
WEB_ATTACKS: dict[tuple[str, str], Attack] = {
    ("mampio:recipe-detail", "get"): Attack(RECIPE),
    ("mampio:recipe-cook", "get"): Attack(RECIPE),
    ("mampio:recipe-pdf", "get"): Attack(RECIPE),
    ("mampio:recipe-update", "get"): Attack(RECIPE),
    ("mampio:recipe-update", "post"): Attack(RECIPE, recipe_editor),
    ("mampio:recipe-delete", "get"): Attack(RECIPE),
    ("mampio:recipe-delete", "post"): Attack(RECIPE),
    ("mampio:recipe-delete", "delete"): Attack(RECIPE),
    ("mampio:recipe-favorite", "post"): Attack(RECIPE, lambda target: {"is_favorite": "1"}),
    ("mampio:recipe-share", "post"): Attack(RECIPE, lambda target: {"action": "share"}),
    ("mampio:recipe-generate-picture", "post"): Attack(RECIPE),
    ("mampio:recipe-add-to-planner", "post"): Attack(RECIPE, lambda target: {"date": "2027-02-01", "meal": "lunch"}),
    ("mampio:recipe-add-to-list", "post"): Attack(RECIPE, lambda target: {"title": "Stolen"}),
    ("mampio:detail", "get"): Attack(LIST),
    ("mampio:update", "get"): Attack(LIST),
    ("mampio:update", "post"): Attack(LIST, list_editor),
    ("mampio:delete", "get"): Attack(LIST),
    ("mampio:delete", "post"): Attack(LIST),
    ("mampio:delete", "delete"): Attack(LIST),
    ("mampio:list-hide-completed", "post"): Attack(LIST, lambda target: {"hide": True}, as_json=True),
    ("mampio:item-create", "post"): Attack(LIST_OF_ITEMS, lambda target: {"name": "hacked", "quantity": "1"}),
    ("mampio:items-delete-completed", "post"): Attack(LIST_OF_ITEMS),
    ("mampio:item-toggle", "post"): Attack({"list_pk": "list", "pk": "item"}, lambda target: {"checked": "true"}),
    ("mampio:article-update", "post"): Attack(ARTICLE, lambda target: {"name": "hacked", "department": ""}),
    ("mampio:article-delete", "post"): Attack(ARTICLE),
    ("mampio:settings-device-sign-out", "post"): Attack({"pk": "device"}),
    ("mfa_edit_webauthn", "get"): Attack(PASSKEY),
    ("mfa_edit_webauthn", "post"): Attack(PASSKEY, lambda target: {"name": "hacked"}),
    ("mfa_edit_webauthn", "put"): Attack(PASSKEY),
    ("mfa_remove_webauthn", "get"): Attack(PASSKEY),
    ("mfa_remove_webauthn", "post"): Attack(PASSKEY),
    ("mfa_remove_webauthn", "delete"): Attack(PASSKEY),
}


def api(kind: str, data: Callable[[Records], dict] = lambda target: {}) -> Attack:
    """An API request with a JSON body to one record of this kind."""
    return Attack({"pk": kind}, data, as_json=True)


HACKED_LIST = {"title": "hacked", "date": "2027-03-01", "items": [{"name": "hacked"}]}
HACKED_RECIPE = {"title": "hacked", "ingredients": [{"name": "hacked"}], "steps": [{"text": "hacked"}]}

# Every API endpoint with an ID, by name and method. test_api.py fails for one that is missing here.
API_ATTACKS: dict[tuple[str, str], Attack] = {
    ("department-detail", "get"): api("department"),
    ("department-detail", "put"): api("department", lambda target: {"name": "hacked"}),
    ("department-detail", "patch"): api("department", lambda target: {"name": "hacked"}),
    ("article-detail", "get"): api("article"),
    ("article-detail", "put"): api("article", lambda target: {"name": "hacked", "department": ""}),
    ("article-detail", "patch"): api("article", lambda target: {"name": "hacked"}),
    ("shopping-item-detail", "get"): api("item"),
    ("shopping-item-detail", "put"): api("item", lambda target: {"name": "hacked", "checked": True}),
    ("shopping-item-detail", "patch"): api("item", lambda target: {"checked": True}),
    ("shopping-item-detail", "delete"): api("item"),
    ("shopping-list-detail", "get"): api("list"),
    ("shopping-list-detail", "put"): api("list", lambda target: HACKED_LIST),
    ("shopping-list-detail", "patch"): api("list", lambda target: {"title": "hacked"}),
    ("shopping-list-detail", "delete"): api("list"),
    ("shopping-list-add-item", "post"): api("list", lambda target: {"name": "hacked"}),
    ("shopping-list-delete-completed", "post"): api("list"),
    ("shopping-list-reorder", "post"): api(
        "list", lambda target: {"item_ids": [target.completed_item.pk, target.item.pk]}
    ),
    ("recipe-detail", "get"): api("recipe"),
    ("recipe-detail", "put"): api("recipe", lambda target: HACKED_RECIPE),
    ("recipe-detail", "patch"): api("recipe", lambda target: {"title": "hacked"}),
    ("recipe-detail", "delete"): api("recipe"),
    ("recipe-add-to-list", "post"): api("recipe", lambda target: {"list_title": "Stolen"}),
    ("recipe-favorite", "post"): api("recipe", lambda target: {"is_favorite": True}),
    ("recipe-image", "put"): Attack(
        {"pk": "recipe"}, lambda target: {"image": SimpleUploadedFile("hacked.png", png((4, 4)), "image/png")}
    ),
    ("recipe-image", "delete"): api("recipe"),
    ("recipe-reorder-ingredients", "post"): api(
        "recipe", lambda target: {"line_ids": [target.recipe.ingredients.get().pk]}
    ),
    ("recipe-reorder-steps", "post"): api("recipe", lambda target: {"line_ids": [target.recipe.steps.get().pk]}),
}
