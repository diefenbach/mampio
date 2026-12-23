"""Browser test of the button that generates a recipe picture, with a local server playing Gemini."""

import re

import pytest
from playwright.sync_api import expect

from mampio.models import Recipe
from mampio.services import create_recipe
from mampio.tests.gemini import error_answer, image_answer, png


def test_generating_a_picture_shows_progress_errors_and_the_marked_picture(
    authenticated_page, user, live_server, gemini
):
    recipe = create_recipe(user, title="Lentil soup")
    gemini.answers = [error_answer(503, "Overloaded"), image_answer(png())]
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    picture = page.locator("#recipe-picture")
    button = picture.get_by_role("button", name="Generate picture")

    expect(picture.get_by_text("3 left today")).to_be_visible()
    button.click()
    expect(picture.get_by_role("alert")).to_contain_text("The picture could not be generated.")

    gemini.may_answer.clear()
    button.click()
    busy = picture.get_by_role("button", name="Generating picture…")
    expect(busy).to_be_disabled()
    gemini.may_answer.set()

    expect(picture.get_by_text("AI-generated")).to_be_visible()
    expect(picture.get_by_role("button", name="Generate again")).to_be_enabled()
    expect(picture.get_by_role("alert")).to_have_count(0)
    expect(picture.get_by_text("2 left today")).to_be_visible()
    recipe = Recipe.objects.get(pk=recipe.pk)
    assert recipe.image_ai_generated
    expect(picture.locator("img")).to_have_attribute("src", re.compile(re.escape(recipe.image.name)))


@pytest.mark.parametrize("width", [1280, 390])
def test_the_hint_stands_beside_the_button_at_the_same_height(authenticated_page, user, live_server, gemini, width):
    recipe = create_recipe(user, title="Lentil soup")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    hint = page.locator("#recipe-picture").get_by_text("3 left today")
    expect(hint).to_be_visible()
    page.evaluate("document.fonts.ready.then(() => null)")

    button_box = page.get_by_role("button", name="Generate picture").bounding_box()
    hint_box = hint.bounding_box()
    assert hint_box["x"] >= button_box["x"] + button_box["width"]
    assert hint_box["y"] == pytest.approx(button_box["y"], abs=0.5)
    assert hint_box["height"] == pytest.approx(button_box["height"], abs=0.5)
