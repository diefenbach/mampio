"""Script injection: HTML and JavaScript in every text of a recipe, list, article, department and device, as they come
in through an import, an assistant or a shared recipe. Every page that shows a text shows it as text, never as markup.

Each check also asserts that the escaped text is on the page, so a page that leaves it out does not pass by accident. The editors of articles and departments and the import page show texts only inside Django's form fields,
which Django escapes itself.
"""

import pytest
from django.urls import reverse
from django.utils.html import escape

from accounts.models import DeviceToken
from mampio.services import create_recipe, set_meal_plan_recipe, share_recipe, week_start_for
from mampio.tests.attacks.helpers import PLANNED_DAY, signed_in

pytestmark = pytest.mark.django_db

# A script tag, and a break-out of an attribute.
PAYLOADS = {"script": "<script>alert(1)</script>", "img": '"><img src=x onerror=alert(1)>'}


@pytest.fixture(params=PAYLOADS.values(), ids=list(PAYLOADS))
def payload(request) -> str:
    return request.param


@pytest.fixture
def markup_client(user, payload):
    """The browser of a user who has the payload in every text of their records."""
    user.departments.update(name=payload)
    department = user.departments.first()
    shopping_list = user.shopping_lists.create(title=payload)
    shopping_list.items.create(name=payload, quantity=payload, department=department)
    user.articles.create(name=payload, department=department)
    recipe = create_recipe(
        user, title=payload, description=payload, ingredients=[{"name": payload, "quantity": payload}], steps=[payload],
    )
    share_recipe(user, recipe_id=recipe.pk)
    set_meal_plan_recipe(user, PLANNED_DAY, recipe)
    DeviceToken.objects.create(user=user, key_hash="x", name=payload)
    return signed_in(user)


def assert_escaped(html: str, payload: str) -> None:
    """The payload is on the page, but only as text."""
    assert payload not in html
    assert escape(payload) in html


@pytest.mark.parametrize("name, record", [
    ("mampio:home", None), ("mampio:list", None), ("mampio:detail", "list"), ("mampio:update", "list"),
    ("mampio:delete", "list"), ("mampio:planner", None),
    ("mampio:recipes", None), ("mampio:recipe-detail", "recipe"), ("mampio:recipe-cook", "recipe"),
    ("mampio:recipe-update", "recipe"), ("mampio:recipe-delete", "recipe"), ("mampio:export-json", None),
    ("mampio:settings", None),
])
def test_stored_texts_are_escaped_on_every_page(markup_client, user, payload, name, record):
    records = {"list": user.shopping_lists.get, "recipe": user.recipes.get}
    url = reverse(name, args=[records[record]().pk] if record else [])

    response = markup_client.get(url, {"week": week_start_for(PLANNED_DAY).isoformat()})

    assert response.status_code == 200
    assert_escaped(response.content.decode(), payload)


def test_a_shared_recipe_is_escaped_for_its_visitors(markup_client, user, client, payload):
    response = client.get(reverse("recipe-public", args=[user.recipes.get().share_token]))

    assert response.status_code == 200
    assert_escaped(response.content.decode(), payload)


def test_an_added_item_is_escaped_in_the_htmx_answer(markup_client, user, payload):
    url = reverse("mampio:item-create", args=[user.shopping_lists.get().pk])

    response = markup_client.post(url, {"name": f"new {payload}", "quantity": "1"}, headers={"HX-Request": "true"})

    assert_escaped(response.content.decode(), f"new {payload}")


def test_the_search_words_are_escaped(markup_client, payload):
    response = markup_client.get(reverse("mampio:recipes"), {"q": payload})

    assert_escaped(response.content.decode(), payload)
