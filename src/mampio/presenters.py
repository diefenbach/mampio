"""Canonical public record shapes shared by REST and MCP."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .models import Recipe, RecipeIngredient, RecipeStep

if TYPE_CHECKING:
    from .services import StepNeed  # services imports this module


def article_data(article):
    """Return an article as JSON-ready data with its department code."""
    return {"id": article.pk, "name": article.name, "department": article.department_code}


def item_data(item):
    """Return a shopping item as JSON-ready data, including its list id, position and timestamps."""
    return {
        **article_data(item), "quantity": item.quantity, "checked": item.checked,
        "position": item.position, "list_id": item.shopping_list_id,
        "created_at": item.created_at.isoformat(), "updated_at": item.updated_at.isoformat(),
    }


def shopping_list_data(shopping_list, *, summary=False):
    """Return a shopping list as JSON-ready data; without `summary` it includes the items."""
    data = {
        "id": shopping_list.pk, "title": shopping_list.title, "icon": shopping_list.icon,
        "date": shopping_list.date.isoformat(), "position": shopping_list.position,
        "created_at": shopping_list.created_at.isoformat(),
        "updated_at": shopping_list.updated_at.isoformat(),
    }
    if not summary:
        data["items"] = [item_data(item) for item in shopping_list.items.all()]
    return data


def recipe_data(
    recipe: Recipe,
    *,
    absolute_url: Callable[[str], str] = lambda value: value,
    summary: bool = False,
    step_ingredients: Callable[[list[RecipeIngredient], list[RecipeStep]], list[list[StepNeed]]] | None = None,
    ai_mark: bool = False,
) -> dict[str, Any]:
    """Return a recipe as JSON-ready data; without `summary` it includes ingredients and steps.

    `absolute_url` turns the stored image's path into a full URL for API and MCP clients. When the
    image URL could not be downloaded in this request, `image_download_error` says why. The REST API and the
    change feed pass `services.step_ingredients`, which adds to each step the `ingredients` it needs; MCP does
    not, because an assistant reads the text itself. They also pass `ai_mark`, which adds `image_ai_generated`, so
    that the apps can label AI-generated pictures; it is false without a picture.
    """
    picture_url = absolute_url(recipe.image.url) if recipe.image else ""
    data = {
        "id": recipe.pk, "title": recipe.title, "description": recipe.description,
        "is_favorite": recipe.is_favorite, "picture_url": picture_url,
        "calories": recipe.calories, "protein": recipe.protein,
        "carbohydrates": recipe.carbohydrates, "fiber": recipe.fiber, "fat": recipe.fat,
        "preparation_minutes": recipe.preparation_minutes, "servings": recipe.servings,
        "position": recipe.position,
        "created_at": recipe.created_at.isoformat(), "updated_at": recipe.updated_at.isoformat(),
    }
    if ai_mark:
        data["image_ai_generated"] = bool(recipe.image) and recipe.image_ai_generated
    if recipe.image_download_error:
        data["image_download_error"] = recipe.image_download_error
    if not summary:
        ingredients, steps = list(recipe.ingredients.all()), list(recipe.steps.all())
        data["ingredients"] = [{"id": line.pk, "name": line.name, "quantity": line.quantity,
                                "position": line.position} for line in ingredients]
        data["steps"] = [{"id": line.pk, "text": line.text, "position": line.position} for line in steps]
        if step_ingredients is not None:
            for step, needed in zip(data["steps"], step_ingredients(ingredients, steps)):
                step["ingredients"] = needed
    return data
