"""Browser tests of the recipe and shopping list editors' actions in German and without JavaScript."""

import pytest
from playwright.sync_api import expect

from mampio.models import ShoppingList
from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

EDITORS = {
    # kind: (German delete label, editor URL)
    "recipe": ("Rezept löschen", "/recipes/{pk}/edit/"),
    "list": ("Liste löschen", "/lists/{pk}/edit/"),
}


def make(kind, user, title):
    if kind == "recipe":
        return create_recipe(user, title=title)
    return ShoppingList.objects.create(user=user, title=title)


def assert_inside_without_wrapping(actions, width):
    """The actions lie fully inside the screen and no label wraps onto a second line."""
    box = actions.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    for button in actions.locator(".btn:visible").all():
        assert button.evaluate("button => button.getClientRects().length") == 1
        height = button.bounding_box()["height"]
        assert height < 2.5 * 16, button.inner_text()


@pytest.mark.parametrize("kind", ["recipe", "list"])
@pytest.mark.parametrize("width", [1440, 390])
def test_editor_actions_fit_with_german_labels(authenticated_page, user, live_server, settings, kind, width):
    """German labels are the longest; the side bar and the change pill must still fit without wrapping."""
    settings.LANGUAGE_CODE = "de"
    obj = make(kind, user, "Markt")
    delete_label, editor_url = EDITORS[kind]
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(live_server.url + editor_url.format(pk=obj.pk))
    expect(page.get_by_role("button", name=delete_label, exact=True)).to_be_visible()
    page.get_by_label("Titel", exact=True).fill("Wochenmarkt")
    actions = page.locator(".editor-side-actions-inner" if width == 1440 else ".editor-change-pill")
    expect(actions.get_by_role("button", name="Speichern", exact=True)).to_be_enabled()
    expect(actions.get_by_text("Verwerfen", exact=True)).to_be_visible()
    assert_inside_without_wrapping(actions, width)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


@pytest.mark.parametrize("kind", ["recipe", "list"])
@pytest.mark.parametrize("width", [1440, 390])
def test_without_javascript_the_editor_saves_and_cancels(browser, live_server, user, kind, width):
    obj = make(kind, user, "Market")
    _, editor_url = EDITORS[kind]
    context = browser.new_context(java_script_enabled=False, viewport={"width": width, "height": 844})
    page = context.new_page()
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    editor = live_server.url + editor_url.format(pk=obj.pk)
    page.goto(editor)
    # From 992 px the side bar, below that the editor's own bar at the bottom.
    actions = page.locator(".editor-side-actions" if width == 1440 else "#editor-actions")
    expect(page.locator(".editor-change-pill")).to_be_hidden()
    cancel = actions.get_by_role("link", name="Cancel", exact=True)
    expect(cancel).to_be_visible()
    cancel.click()
    expect(page).not_to_have_url(editor)
    page.goto(editor)
    page.get_by_label("Title", exact=True).fill("Weekly market")
    actions.get_by_role("button", name="Save", exact=True).click()
    expect(page.get_by_role("heading", name="Weekly market", exact=True)).to_be_visible()
    obj.refresh_from_db()
    assert obj.title == "Weekly market"
    context.close()
