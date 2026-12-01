"""Editor validation: a line ID submitted twice is rejected before anything is saved."""

import pytest
from django.urls import reverse

from mampio.models import ShoppingItem
from mampio.services import create_recipe

from .test_list_editor import list_editor_data
from .test_recipe_editor import editor_data

DUPLICATE_ERROR = "Each line can only be submitted once."


@pytest.mark.django_db
@pytest.mark.parametrize("conflict", [
    {"steps-1-text": "Overwritten"},
    {"steps-1-text": "Overwritten", "steps-1-DELETE": "on"},
    {"steps-0-DELETE": "on", "steps-1-text": "Overwritten"},
], ids=["edit-edit", "edit-delete", "delete-edit"])
def test_recipe_editor_rejects_the_same_step_id_twice(client, user, conflict):
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Onion"}], steps=["Chop", "Simmer"])
    chop, simmer = recipe.steps.all()
    client.force_login(user)
    data = editor_data(recipe, **{"steps-1-id": str(chop.pk)}, **conflict)
    response = client.post(reverse("mampio:recipe-update", args=[recipe.pk]), data)
    assert response.status_code == 422
    assert DUPLICATE_ERROR in response.content.decode()
    assert list(recipe.steps.values_list("pk", "text")) == [(chop.pk, "Chop"), (simmer.pk, "Simmer")]


@pytest.mark.django_db
def test_recipe_editor_rejects_the_same_ingredient_id_twice(client, user):
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Onion"}, {"name": "Carrot"}], steps=["Chop"])
    onion, carrot = recipe.ingredients.all()
    client.force_login(user)
    data = editor_data(recipe, **{"ingredients-1-id": str(onion.pk), "ingredients-1-name": "Leek"})
    response = client.post(reverse("mampio:recipe-update", args=[recipe.pk]), data)
    assert response.status_code == 422
    assert DUPLICATE_ERROR in response.content.decode()
    assert list(recipe.ingredients.values_list("pk", "name")) == [(onion.pk, "Onion"), (carrot.pk, "Carrot")]


@pytest.mark.django_db
def test_list_editor_rejects_a_delete_and_an_edit_of_the_same_item(client, user, shopping_list):
    onion = ShoppingItem.objects.create(shopping_list=shopping_list, name="Onion", position=1)
    carrot = ShoppingItem.objects.create(shopping_list=shopping_list, name="Carrot", position=2)
    client.force_login(user)
    data = list_editor_data(shopping_list, **{"items-0-DELETE": "on", "items-1-id": str(onion.pk), "items-1-name": "Leek"})
    response = client.post(reverse("mampio:update", args=[shopping_list.pk]), data)
    assert response.status_code == 422
    assert DUPLICATE_ERROR in response.content.decode()
    assert list(shopping_list.items.values_list("pk", "name")) == [(onion.pk, "Onion"), (carrot.pk, "Carrot")]

