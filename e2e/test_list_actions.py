"""Browser tests of the action bar on the shopping list page: edit, hide completed, delete completed, delete list."""

import pytest
from playwright.sync_api import expect

from mampio.models import ShoppingItem, ShoppingList

# Left to right; Edit list sits directly left of Delete list.
NAMES = ["Hide completed", "Delete completed", "Edit list", "Delete list"]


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
@pytest.mark.parametrize("width", [1280, 768, 390])
def test_list_action_bar_holds_the_list_actions(authenticated_page, user, live_server, width):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    done = ShoppingItem.objects.create(shopping_list=shopping_list, name="Tofu", checked=True)
    ShoppingItem.objects.create(shopping_list=shopping_list, name="Rice")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    actions = page.locator("#list-actions")
    buttons = [action(actions, name) for name in NAMES]
    for button in buttons:
        expect(button).to_be_visible()
        expect(button.locator("span:visible")).to_have_count(1)
    boxes = [button.bounding_box() for button in buttons]
    assert [box["x"] for box in boxes] == sorted(box["x"] for box in boxes)
    assert len({round(box["y"]) for box in boxes}) == 1
    assert_actions_fit(page, actions, width)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    # The bar is fixed to the bottom: full width on phones, a centred pill on wide screens.
    bar = actions.bounding_box()
    if width < 768:
        assert abs(bar["y"] + bar["height"] - 844) <= 1 and bar["width"] >= width - 1
    else:
        assert abs(bar["x"] + bar["width"] / 2 - width / 2) <= 1
    # The header and the row above the list no longer carry their own buttons.
    expect(page.locator("header").get_by_role("link", name="Edit list", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Hide completed", exact=True)).to_have_count(1)

    # Hide completed works from the bar and switches its label.
    completed = page.locator(f'.shopping-item[data-item-id="{done.pk}"]')
    buttons[0].click()
    expect(completed).to_be_hidden()
    toggle = actions.get_by_role("button", name="Show completed", exact=True)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle.locator("span:visible")).to_have_count(1)
    assert_actions_fit(page, actions, width)
    toggle.click()
    expect(completed).to_be_visible()

    # Delete completed from the bar.
    buttons[1].click()
    page.locator("#delete-completed-modal").get_by_role("button", name="Delete permanently", exact=True).click()
    expect(completed).to_have_count(0)
    expect(buttons[1]).to_be_disabled()
    assert list(shopping_list.items.values_list("name", flat=True)) == ["Rice"]


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390])
def test_list_action_bar_deletes_the_list_after_confirmation(authenticated_page, user, live_server, width):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    delete = action(page.locator("#list-actions"), "Delete list")
    delete.click()
    modal = page.get_by_role("dialog", name="Delete list?", exact=True)
    expect(modal).to_be_visible()
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_be_hidden()
    assert ShoppingList.objects.filter(pk=shopping_list.pk).exists()

    delete.click()
    modal.get_by_role("button", name="Delete permanently", exact=True).click()
    expect(page).to_have_url(f"{live_server.url}/lists/")
    expect(page.get_by_text("Shopping list deleted.")).to_be_visible()
    assert not ShoppingList.objects.filter(pk=shopping_list.pk).exists()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_list_action_bar_opens_the_editor(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    action(page.locator("#list-actions"), "Edit list").click()
    expect(page).to_have_url(f"{live_server.url}/lists/{shopping_list.pk}/edit/")
    expect(page.locator("#list-editor-form")).to_be_visible()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 768, 390])
def test_list_action_bar_fits_with_german_labels(authenticated_page, user, live_server, settings, width):
    """German labels are the longest; the bar must still fit on one line inside the screen, in both toggle states."""
    settings.LANGUAGE_CODE = "de"
    shopping_list = ShoppingList.objects.create(user=user, title="Markt")
    ShoppingItem.objects.create(shopping_list=shopping_list, name="Tofu", checked=True)
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    actions = page.locator("#list-actions")
    expect(actions.get_by_role("button", name="Liste löschen", exact=True)).to_be_visible()
    # The short labels on every screen width, also on wide screens.
    expect(actions.locator(".btn span:visible")).to_have_text(["Ausblenden", "Aufräumen", "Bearbeiten", "Löschen"])
    assert_actions_fit(page, actions, width)
    actions.get_by_role("button", name="Erledigte ausblenden", exact=True).click()
    expect(actions.get_by_role("button", name="Erledigte anzeigen", exact=True)).to_be_visible()
    expect(actions.locator(".btn span:visible")).to_have_text(["Anzeigen", "Aufräumen", "Bearbeiten", "Löschen"])
    assert_actions_fit(page, actions, width)
