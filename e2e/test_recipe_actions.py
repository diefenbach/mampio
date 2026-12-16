"""Browser tests of editing and deleting a recipe from the action bar on its detail page."""

import re

import pytest
from playwright.sync_api import expect

from mampio.models import Recipe
from mampio.services import create_recipe


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1440, 768, 390])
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
        expect(button).to_have_attribute("title", re.compile(".+"))
    # In that order, Delete last: one row that fits the screen, from 992 px one column (the side bar).
    boxes = [button.bounding_box() for button in buttons]
    if width >= 992:
        assert [box["y"] for box in boxes] == sorted(box["y"] for box in boxes)
        assert len({round(box["x"]) for box in boxes}) == 1
    else:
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
@pytest.mark.parametrize(("width", "labels"), [
    (1440, ["Kochen", "Planen", "Zur Liste", "Teilen", "PDF", "Bearbeiten", "Löschen"]),
    (768, ["Kochen"]),
    (390, []),
])
def test_recipe_action_bar_fits_with_german_labels(authenticated_page, user, live_server, settings, width, labels):
    """German labels are the longest: phones show icons only, small tablets only label Cook, the side bar labels
    everything, and no label wraps or leaves the screen."""
    settings.LANGUAGE_CODE = "de"
    recipe = create_recipe(user, title="Suppe")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    actions = page.locator("#recipe-actions")
    expect(actions.get_by_role("button", name="Rezept löschen", exact=True)).to_be_visible()
    assert shown_labels(actions) == labels
    assert_actions_fit(page, actions, width)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("width", "layout"), [(390, "bar"), (768, "row"), (1280, "side")])
def test_recipe_actions_are_a_bottom_bar_a_row_or_the_side_bar(authenticated_page, user, live_server, width, layout):
    """Phones keep the actions at the bottom of the screen; tablets show them under the header, where they
    scroll away with the page; from 992 px they are the side bar, which stays beside the recipe. None of them
    covers the footer."""
    recipe = create_recipe(user, title="Soup", ingredients=[{"name": "Water"}], steps=[f"Step {n}" for n in range(1, 13)])
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 600})
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    actions = page.locator("#recipe-actions")
    header = page.locator("header.list-detail-header").bounding_box()
    bar = actions.bounding_box()
    if layout == "row":
        ingredients = page.locator("#ingredients-section").bounding_box()
        assert header["y"] + header["height"] <= bar["y"] and bar["y"] + bar["height"] <= ingredients["y"]
    elif layout == "side":
        assert bar["x"] >= header["x"] + header["width"]

    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

    bar = actions.bounding_box()
    if layout == "bar":
        assert round(bar["y"] + bar["height"]) == 600
    elif layout == "row":
        assert bar["y"] + bar["height"] <= 0
    else:
        assert bar["y"] < 600 and bar["y"] + bar["height"] > 0
    footer = page.locator(".app-footer").get_by_role("link").last.bounding_box()
    assert footer["y"] + footer["height"] <= bar["y"] or bar["y"] + bar["height"] <= footer["y"]


def shown_labels(actions):
    """The labels a sighted user reads; visually hidden ones stay for screen readers only."""
    return actions.locator(".btn span:visible").evaluate_all(
        "spans => spans.filter(span => span.getBoundingClientRect().width > 1).map(span => span.textContent.trim())")


def assert_actions_fit(page, actions, width):
    """The bar lies fully inside the screen, in one row (one column from 992 px), and no label wraps onto a second
    line."""
    box = actions.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    buttons = actions.locator(".btn:visible").all()
    assert len({round(button.bounding_box()["x" if width >= 992 else "y"]) for button in buttons}) == 1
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
