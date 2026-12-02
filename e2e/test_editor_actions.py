"""Browser tests of the action bar in the recipe and shopping list editors: save, cancel, delete."""

import pytest
from playwright.sync_api import expect

from mampio.models import ShoppingList
from mampio.services import create_recipe

EDITORS = {
    # kind: (delete label, German delete label, detail URL, editor URL)
    "recipe": ("Delete recipe", "Rezept löschen", "/recipes/{pk}/", "/recipes/{pk}/edit/"),
    "list": ("Delete list", "Liste löschen", "/lists/{pk}/", "/lists/{pk}/edit/"),
}


def make(kind, user, title):
    if kind == "recipe":
        return create_recipe(user, title=title)
    return ShoppingList.objects.create(user=user, title=title)


def action(actions, name):
    return actions.get_by_role("button", name=name, exact=True).or_(actions.get_by_role("link", name=name, exact=True))


def assert_actions_fit(page, actions, width):
    """The bar lies fully inside the screen and no label wraps onto a second line."""
    box = actions.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    for label in actions.locator(".btn span:visible").all():
        assert label.evaluate("span => span.getClientRects().length") == 1


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("kind", ["recipe", "list"])
@pytest.mark.parametrize("width", [1280, 768, 390])
def test_editor_action_bar_holds_save_cancel_and_delete(authenticated_page, user, live_server, kind, width):
    obj = make(kind, user, "Market")
    delete_label, _, _, editor_url = EDITORS[kind]
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(live_server.url + editor_url.format(pk=obj.pk))
    actions = page.locator("#editor-actions")
    buttons = [action(actions, name) for name in ["Save", "Cancel", delete_label]]
    for button in buttons:
        expect(button).to_be_visible()
        expect(button.locator("span:visible")).to_have_count(1)
    boxes = [button.bounding_box() for button in buttons]
    assert [box["x"] for box in boxes] == sorted(box["x"] for box in boxes)
    assert len({round(box["y"]) for box in boxes}) == 1
    assert_actions_fit(page, actions, width)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    bar = actions.bounding_box()
    if width < 768:
        assert abs(bar["y"] + bar["height"] - 844) <= 1 and bar["width"] >= width - 1
    else:
        assert abs(bar["x"] + bar["width"] / 2 - width / 2) <= 1
    # Save and Cancel exist only once: the bar replaces the buttons above the form and the old footer.
    expect(page.get_by_role("button", name="Save", exact=True)).to_have_count(1)
    expect(page.get_by_role("link", name="Cancel", exact=True)).to_have_count(1)
    expect(page.get_by_role("button", name=delete_label, exact=True)).to_have_count(1)


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("kind", ["recipe", "list"])
def test_editor_action_bar_saves_cancels_and_deletes(authenticated_page, user, live_server, kind):
    obj = make(kind, user, "Market")
    delete_label, _, detail_url, editor_url = EDITORS[kind]
    detail = live_server.url + detail_url.format(pk=obj.pk)
    editor = live_server.url + editor_url.format(pk=obj.pk)
    model = type(obj)
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    actions = page.locator("#editor-actions")

    page.goto(editor)
    page.get_by_label("Title", exact=True).fill("Weekly market")
    action(actions, "Save").click()
    expect(page).to_have_url(detail)
    expect(page.get_by_role("heading", name="Weekly market", exact=True)).to_be_visible()
    assert model.objects.get(pk=obj.pk).title == "Weekly market"

    page.goto(editor)
    action(actions, "Cancel").click()
    expect(page).to_have_url(detail)

    page.goto(editor)
    action(actions, delete_label).click()
    modal = page.locator(".modal.show")
    expect(modal).to_be_visible()
    modal.get_by_role("button", name="Delete permanently", exact=True).click()
    expect(page).not_to_have_url(editor)
    assert not model.objects.filter(pk=obj.pk).exists()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("kind", ["recipe", "list"])
@pytest.mark.parametrize("width", [1280, 768, 390])
def test_editor_action_bar_fits_with_german_labels(authenticated_page, user, live_server, settings, kind, width):
    """German labels are the longest; the bar must still fit on one line inside the screen."""
    settings.LANGUAGE_CODE = "de"
    obj = make(kind, user, "Markt")
    _, delete_label, _, editor_url = EDITORS[kind]
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(live_server.url + editor_url.format(pk=obj.pk))
    actions = page.locator("#editor-actions")
    expect(actions.get_by_role("button", name=delete_label, exact=True)).to_be_visible()
    assert_actions_fit(page, actions, width)

