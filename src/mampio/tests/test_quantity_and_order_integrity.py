"""Merged quantities and reordering keep data intact or fail without changes."""

from datetime import date
from importlib import import_module

import pytest
from django.apps import apps

from mampio.services import (
    create_item, create_recipe, create_shopping_list, reorder_items, reorder_recipe_lines,
)


@pytest.mark.django_db
@pytest.mark.parametrize("quantity", ["1/2 l", "1 1/2 cups", "1-2 pieces", "1–2 pieces"])
def test_unsupported_amounts_are_preserved_across_repeated_merges(user, quantity):
    shopping_list = create_shopping_list(user, title="Shop", date=date.today())
    for count in range(1, 4):
        item = create_item(shopping_list, name="Ingredient", quantity=quantity)
        assert item.quantity == ", ".join([quantity] * count)


@pytest.mark.django_db
def test_merged_quantity_overflow_does_not_change_item_or_article(user):
    shopping_list = create_shopping_list(user, title="Shop", date=date.today())
    item = create_item(shopping_list, name="Milk", quantity="1 " + "a" * 98, checked=True)
    with pytest.raises(ValueError, match="100"):
        create_item(shopping_list, name="Milk", quantity="1 " + "b" * 98)
    item.refresh_from_db()
    assert item.quantity == "1 " + "a" * 98
    assert item.checked is True
    item.full_clean()


@pytest.mark.django_db
@pytest.mark.parametrize("kind", ["items", "ingredient", "step"])
def test_reordering_requires_all_children_and_preserves_existing_positions(user, kind):
    if kind == "items":
        parent = create_shopping_list(user, title="Shop", date=date.today(), items=[{"name": "A"}, {"name": "B"}])
        manager = parent.items
        def reorder(ids):
            return reorder_items(parent, ids)
    else:
        parent = create_recipe(user, title="Recipe", ingredients=[{"name": "A"}, {"name": "B"}], steps=["A", "B"])
        manager = parent.ingredients if kind == "ingredient" else parent.steps
        def reorder(ids):
            return reorder_recipe_lines(parent, kind, ids)
    original = list(manager.values_list("pk", "position"))
    ids = [pk for pk, _ in original]
    for invalid in [[], [ids[-1]], [ids[0], ids[0]], [ids[0], 9999999]]:
        with pytest.raises(ValueError):
            reorder(invalid)
        assert list(manager.values_list("pk", "position")) == original
    reorder(ids[::-1])
    assert list(manager.values_list("pk", flat=True)) == ids[::-1]


@pytest.mark.django_db
def test_create_recipe_keeps_lines_at_positions_from_zero_apart(user):
    """Position 0 used to count as missing, so the first two lines were both stored at position 1."""
    recipe = create_recipe(
        user, title="Soup",
        ingredients=[{"name": "A", "position": 0}, {"name": "B", "position": 1}, {"name": "C", "position": 2}],
        steps=[{"text": "B", "position": 1}, {"text": "A", "position": 0}],
    )
    assert list(recipe.ingredients.values_list("name", "position")) == [("A", 1), ("B", 2), ("C", 3)]
    assert list(recipe.steps.values_list("text", "position")) == [("A", 1), ("B", 2)]


@pytest.mark.django_db
def test_migration_renumbers_stored_lines_in_the_displayed_order(user):
    """Recipes stored before the fix have two lines at position 1; numbering keeps the order users see."""
    broken = create_recipe(user, title="Broken")
    clean = create_recipe(user, title="Clean", ingredients=[{"name": "A"}, {"name": "B"}], steps=["A", "B"])
    for name, position in (("C", 2), ("A", 1), ("B", 1)):
        broken.ingredients.create(name=name, position=position)
    for text, position in (("B", 3), ("A", 0)):
        broken.steps.create(text=text, position=position)
    shown = list(broken.ingredients.values_list("pk", flat=True)), list(broken.steps.values_list("pk", flat=True))
    before = broken.updated_at, clean.updated_at
    renumber = import_module("mampio.migrations.0010_renumber_recipe_lines").renumber_recipe_lines

    renumber(apps, None)

    broken.refresh_from_db()
    clean.refresh_from_db()
    assert list(broken.ingredients.values_list("pk", "position")) == list(zip(shown[0], [1, 2, 3], strict=True))
    assert list(broken.steps.values_list("pk", "position")) == list(zip(shown[1], [1, 2], strict=True))
    # Synced apps fetch a recipe again only when its timestamp changed.
    assert broken.updated_at > before[0]
    assert clean.updated_at == before[1]

    renumbered_at = broken.updated_at
    renumber(apps, None)
    broken.refresh_from_db()
    assert broken.updated_at == renumbered_at
