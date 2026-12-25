"""Browser tests of the recipe page reached from an editor that was opened directly.

HTMX then swaps only `main`, so the recipe page depends on the scripts the editor page loaded.
"""

import re

import pytest
from playwright.sync_api import Page, expect

from mampio.models import Recipe
from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def recipe(user) -> Recipe:
    recipe = create_recipe(user, title="Curry", servings=4, ingredients=[{"name": "Tofu", "quantity": "400 g"}])
    recipe.share_token = "e2e-direct-load-share-token"
    recipe.save(update_fields=["share_token"])
    return recipe


def open_editor_directly(page: Page, live_server, recipe: Recipe) -> None:
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/edit/")
    page.evaluate("window.loadedOnce = true")


def go_back_to_recipe(page: Page) -> None:
    page.get_by_role("link", name="Back", exact=True).click()
    expect_swapped_recipe(page, "Curry")


def expect_swapped_recipe(page: Page, title: str) -> None:
    """The recipe page is shown and came by an HTMX swap, not by a full page load."""
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
    assert page.evaluate("window.loadedOnce") is True


def test_copy_link_works_after_going_back(authenticated_page, live_server, recipe):
    page = authenticated_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    open_editor_directly(page, live_server, recipe)
    go_back_to_recipe(page)

    page.get_by_role("button", name="Share recipe").click()
    dialog = page.get_by_role("dialog", name="Share recipe")
    dialog.get_by_role("button", name="Copy link").click()

    expect(dialog.get_by_text("Copied", exact=True)).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == f"{live_server.url}/r/{recipe.share_token}/"


def test_cooking_key_works_after_going_back(authenticated_page, live_server, recipe):
    page = authenticated_page
    open_editor_directly(page, live_server, recipe)
    go_back_to_recipe(page)

    page.keyboard.press("c")

    expect(page).to_have_url(re.compile(rf"/recipes/{recipe.pk}/cook/$"))


def test_double_click_on_servings_counts_twice_after_saving(authenticated_page, live_server, recipe):
    page = authenticated_page
    open_editor_directly(page, live_server, recipe)
    page.get_by_label("Title", exact=True).fill("Green curry")
    page.get_by_role("button", name="Save", exact=True).click()
    expect_swapped_recipe(page, "Green curry")
    control = page.get_by_role("group", name="Servings", exact=True)

    control.get_by_role("link", name="More servings", exact=True).dblclick()

    expect(control.locator(".servings-count")).to_have_text("6")
    expect(page.locator("#ingredients")).to_contain_text("600 g")


def test_native_share_button_shows_after_going_back_and_after_browser_history(authenticated_page, live_server, recipe):
    page = authenticated_page
    # Headless Chromium has no share sheet; a browser that has one shows the button.
    page.add_init_script("navigator.share = async () => {}")
    open_editor_directly(page, live_server, recipe)
    go_back_to_recipe(page)
    share = page.get_by_role("button", name="Share recipe")
    native = page.get_by_role("dialog", name="Share recipe").get_by_role("button", name="Share…", exact=True)

    share.click()
    expect(native).to_be_visible()
    page.get_by_role("dialog", name="Share recipe").get_by_role("button", name="Close", exact=True).click()
    expect(page.locator(".modal-backdrop")).to_have_count(0)

    page.go_back()
    expect(page.get_by_role("heading", name="Edit recipe", exact=True)).to_be_visible()
    page.go_forward()
    expect_swapped_recipe(page, "Curry")
    share.click()
    expect(native).to_be_visible()
