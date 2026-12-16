"""Recipe search on the recipe list: every word in the title, description, or an ingredient name."""

import pytest
from django.urls import reverse

from mampio.models import Recipe
from mampio.services import create_recipe, search_recipes

pytestmark = pytest.mark.django_db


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
