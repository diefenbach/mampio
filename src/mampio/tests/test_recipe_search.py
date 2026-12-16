"""Recipe search on the recipe list: matching rule, live (HTMX) results, and history restore."""

import pytest
from django.urls import reverse

from mampio.models import Recipe
from mampio.services import create_recipe, search_recipes

pytestmark = pytest.mark.django_db

LIVE_SEARCH = {"HX-Request": "true", "HX-Target": "recipe-results"}


@pytest.fixture
def recipes(user, other_user):
    """Three recipes of the user and one of another user that would match every search below."""
    curry = create_recipe(user, title="Red curry", description="Weeknight dinner",
                          ingredients=[{"name": "Smoked tofu"}, {"name": "Silken tofu"}, {"name": "Coconut milk"}],
                          steps=["Simmer with chickpeas"])
    salad = create_recipe(user, title="Tofu salad", description="Summer lunch", ingredients=[{"name": "Cucumber"}])
    soup = create_recipe(user, title="Lentil soup", description="With coconut", ingredients=[{"name": "Red lentils"}])
    create_recipe(other_user, title="Tofu coconut curry", ingredients=[{"name": "Tofu"}, {"name": "Coconut milk"}])
    return {"curry": curry, "salad": salad, "soup": soup}


@pytest.mark.parametrize(("query", "expected"), [
    ("tofu", ["curry", "salad"]),  # title of one, two ingredients of the other, each listed once
    ("TOFU coconut", ["curry"]),  # every word must match, in any field
    ("coconut", ["curry", "soup"]),  # ingredient name or description
    ("dinner smoked", ["curry"]),  # description and ingredient together
    ("chickpeas", []),  # step text is not searched
    ("tofu lentils", []),
])
def test_recipe_list_search_matches_title_description_and_ingredients(client, user, recipes, query, expected):
    client.force_login(user)

    response = client.get(reverse("mampio:recipes"), {"q": query})

    titles = [recipe.title for recipe in response.context["recipes"]]
    assert sorted(titles) == sorted(recipes[name].title for name in expected)
    assert len(titles) == len(set(titles))


def test_search_recipes_narrows_a_queryset_without_duplicates(user, recipes):
    found = search_recipes(Recipe.objects.filter(user=user), "tofu")

    assert sorted(recipe.pk for recipe in found) == sorted([recipes["curry"].pk, recipes["salad"].pk])


def test_live_search_renders_only_the_results_with_out_of_band_controls(client, user, recipes):
    client.force_login(user)

    response = client.get(reverse("mampio:recipes"), {"q": "tofu"}, headers=LIVE_SEARCH)

    content = response.content.decode()
    assert "<html" not in content
    assert 'id="recipe-search"' not in content
    assert "Red curry" in content and "Tofu salad" in content and "Lentil soup" not in content
    reset, rest = content.split('id="recipe-reset"', 1)[1].split("</span>", 1)
    assert 'hx-swap-oob="true"' in reset and reverse("mampio:recipes") in reset and "Reset filters" in reset
    edit_toggle = content.split('id="recipe-edit-toggle"', 1)[1].split("</span>", 1)[0]
    assert 'hx-swap-oob="true"' in edit_toggle and "data-edit-toggle" in edit_toggle


def test_live_search_without_results_clears_the_edit_button_and_shows_the_empty_state(client, user, recipes):
    client.force_login(user)

    response = client.get(reverse("mampio:recipes"), {"q": "pizza"}, headers=LIVE_SEARCH)

    content = response.content.decode()
    assert "No matching recipes" in content
    edit_toggle = content.split('id="recipe-edit-toggle"', 1)[1].split("</span>", 1)[0]
    assert "data-edit-toggle" not in edit_toggle


def test_live_search_without_a_query_hides_the_reset_link(client, user, recipes):
    client.force_login(user)

    response = client.get(reverse("mampio:recipes"), {"q": ""}, headers=LIVE_SEARCH)

    reset = response.content.decode().split('id="recipe-reset"', 1)[1].split("</span>", 1)[0]
    assert "Reset filters" not in reset


def test_history_restore_gets_the_full_page(client, user, recipes):
    """htmx asks again for a page missing from its history cache and swaps the whole body."""
    client.force_login(user)

    response = client.get(reverse("mampio:recipes"), {"q": "tofu"},
                          headers={**LIVE_SEARCH, "HX-History-Restore-Request": "true"})

    content = response.content.decode()
    assert "<html" in content and 'id="recipe-search"' in content and 'value="tofu"' in content
    assert 'hx-swap-oob' not in content


def test_other_htmx_requests_get_the_full_page(client, user, recipes):
    """Saving in the recipe editor swaps <main> with the page it redirects to, so that page must be whole."""
    client.force_login(user)

    response = client.get(reverse("mampio:recipes"), headers={"HX-Request": "true", "HX-Target": "main"})

    content = response.content.decode()
    assert "<main" in content and 'id="recipe-search"' in content and "hx-swap-oob" not in content


def test_full_page_has_no_out_of_band_controls(client, user, recipes):
    client.force_login(user)

    content = client.get(reverse("mampio:recipes"), {"q": "tofu"}).content.decode()

    assert content.count('id="recipe-reset"') == 1 and content.count('id="recipe-edit-toggle"') == 1
    assert "hx-swap-oob" not in content
