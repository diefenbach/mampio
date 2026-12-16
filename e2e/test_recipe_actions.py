"""Browser tests of editing and deleting a recipe from the action bar on its detail page."""

import pytest
from playwright.sync_api import expect

from mampio.models import Recipe
from mampio.services import create_recipe


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 768, 390])
def test_recipe_action_bar_holds_edit_and_delete(authenticated_page, user, live_server, width):
    recipe = create_recipe(user, title="Soup")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    actions = page.locator("#recipe-actions")
    assert_actions_fit(page, actions, width)
    names = ["Cook", "Plan recipe", "Add to a shopping list", "Download PDF", "Edit recipe", "Delete recipe"]
    buttons = [actions.get_by_role("button", name=name, exact=True).or_(actions.get_by_role("link", name=name, exact=True)) for name in names]
    # Phones leave the PDF action out of the bar.
    pdf = buttons[3]
    if width < 768:
        expect(pdf).to_be_hidden()
        buttons.remove(pdf)
    for button in buttons:
        expect(button).to_be_visible()
        expect(button.locator("span:visible")).to_have_count(1)
    # Left to right in that order, Delete last; all in one row that fits the screen.
    boxes = [button.bounding_box() for button in buttons]
    assert [box["x"] for box in boxes] == sorted(box["x"] for box in boxes)
    assert len({round(box["y"]) for box in boxes}) == 1
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    # The header no longer has its own edit button.
    expect(page.locator("header").get_by_role("link", name="Edit recipe", exact=True)).to_have_count(0)

    delete = buttons[-1]
    delete.click()
    modal = page.get_by_role("dialog", name="Delete recipe?", exact=True)
    expect(modal).to_be_visible()
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_be_hidden()
    assert Recipe.objects.filter(pk=recipe.pk).exists()

    delete.click()
    modal.get_by_role("button", name="Delete permanently", exact=True).click()
    expect(page).to_have_url(f"{live_server.url}/recipes/")
    expect(page.get_by_text("Recipe deleted.")).to_be_visible()
    assert not Recipe.objects.filter(pk=recipe.pk).exists()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 768, 390])
def test_recipe_action_bar_fits_with_german_labels(authenticated_page, user, live_server, settings, width):
    """German labels are the longest; the bar must still fit on one line inside the screen."""
    settings.LANGUAGE_CODE = "de"
    recipe = create_recipe(user, title="Suppe")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    actions = page.locator("#recipe-actions")
    expect(actions.get_by_role("button", name="Rezept löschen", exact=True)).to_be_visible()
    # The short labels on every screen width, also on wide screens; phones have no PDF action.
    pdf = ["PDF"] if width >= 768 else []
    expected = ["Kochen", "Planen", "Zur Liste", "Teilen", *pdf, "Bearbeiten", "Löschen"]
    expect(actions.locator(".btn span:visible")).to_have_text(expected)
    assert_actions_fit(page, actions, width)


def assert_actions_fit(page, actions, width):
    """The bar lies fully inside the screen and no label wraps onto a second line."""
    box = actions.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    for label in actions.locator(".btn span:visible").all():
        assert label.evaluate("span => span.getClientRects().length") == 1


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_recipe_action_bar_opens_the_editor(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Soup")
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.locator("#recipe-actions").get_by_role("link", name="Edit recipe", exact=True).click()
    expect(page.get_by_role("heading", name="Edit recipe", exact=True)).to_be_visible()
    expect(page).to_have_url(f"{live_server.url}/recipes/{recipe.pk}/edit/")
