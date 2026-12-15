"""Browser tests of the multi-column layout of ingredients and steps on wider screens."""

import pytest
from playwright.sync_api import Locator, Page, expect

from mampio.services import create_recipe

LONG_STEP = "Stir the batter slowly until it is smooth and shiny, " * 6


@pytest.fixture
def recipe(user):
    return create_recipe(
        user,
        title="Pancakes",
        ingredients=[{"name": f"Spice {n}", "quantity": f"{n} tsp"} for n in range(1, 7)],
        steps=["Step one.", "Step two.", "Step three.", LONG_STEP, "Step five."],
    )


def left_edges(lines: Locator) -> list[float]:
    """Return the distinct left edges of the lines, rounded to whole pixels, from left to right."""
    return sorted({round(box["x"]) for box in (line.bounding_box() for line in lines.all()) if box})


def open_detail(page: Page, url: str, width: int) -> None:
    """Show the recipe page at the given window width."""
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(url)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_very_wide_screens_show_the_steps_in_two_columns_top_to_bottom(authenticated_page, live_server, recipe):
    page = authenticated_page
    open_detail(page, f"{live_server.url}/recipes/{recipe.pk}/", 1600)
    steps = page.locator("#steps .recipe-line")
    expect(steps).to_have_count(5)
    boxes = [step.bounding_box() for step in steps.all()]

    # Five steps give three rows: 1-3 on the left, 4-5 on the right.
    assert boxes[0]["x"] == boxes[1]["x"] == boxes[2]["x"] < boxes[3]["x"] == boxes[4]["x"]
    assert boxes[0]["y"] < boxes[1]["y"] < boxes[2]["y"]
    # Step 1 sits beside the long step 4 and takes its height.
    assert boxes[3]["y"] == boxes[0]["y"]
    assert boxes[3]["height"] > 100
    assert boxes[0]["height"] == boxes[3]["height"]
    assert boxes[1]["height"] == boxes[4]["height"]


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("width", "ingredient_columns", "step_columns"), [(390, 1, 1), (1000, 2, 1)])
def test_ingredients_use_two_columns_from_tablet_width(
    authenticated_page, live_server, recipe, width, ingredient_columns, step_columns
):
    page = authenticated_page
    open_detail(page, f"{live_server.url}/recipes/{recipe.pk}/", width)
    expect(page.locator("#ingredients .recipe-line")).to_have_count(6)

    assert len(left_edges(page.locator("#ingredients .recipe-line"))) == ingredient_columns
    assert len(left_edges(page.locator("#steps .recipe-line"))) == step_columns


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_cooking_mode_shows_three_ingredient_columns_that_still_strike_through(
    authenticated_page, live_server, recipe
):
    page = authenticated_page
    page.set_viewport_size({"width": 1400, "height": 900})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/cook/")
    page.get_by_text("Ingredients").click()
    ingredients = page.locator(".cook-ingredient")
    expect(ingredients.first).to_be_visible()

    assert len(left_edges(ingredients)) == 3
    # Quantity and name stay together on one line of a column.
    first = ingredients.first.bounding_box()
    assert first and first["height"] < 80

    ingredient = page.get_by_role("button", name="5 tsp Spice 5", exact=True)
    ingredient.click()
    expect(ingredient).to_have_attribute("aria-pressed", "true")
    expect(ingredient).to_have_css("text-decoration-line", "line-through")
