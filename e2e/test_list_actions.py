"""Browser tests of the action bar on the shopping list page: edit, hide completed, delete completed, delete list."""

import re

import pytest
from playwright.sync_api import expect

from mampio.models import ShoppingItem, ShoppingList

# Left to right; Edit list sits directly left of Delete list.
NAMES = ["Hide completed", "Delete completed", "Edit list", "Delete list"]


def action(actions, name):
    return actions.get_by_role("button", name=name, exact=True).or_(actions.get_by_role("link", name=name, exact=True))


def shown_labels(actions):
    """The labels a sighted user reads; visually hidden ones stay for screen readers only."""
    return actions.locator(".btn span:visible").evaluate_all(
        "spans => spans.filter(span => span.getBoundingClientRect().width > 1).map(span => span.textContent.trim())")


def assert_actions_fit(page, actions, width):
    """The bar lies fully inside the screen, in one row (one column from 992 px), and no label wraps."""
    box = actions.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    buttons = actions.locator(".btn:visible").all()
    assert len({round(button.bounding_box()["x" if width >= 992 else "y"]) for button in buttons}) == 1
    for label in actions.locator(".btn span:visible").all():
        assert label.evaluate("span => span.getClientRects().length") == 1


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1440, 768, 390])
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
        expect(button).to_have_attribute("title", re.compile(".+"))
    boxes = [button.bounding_box() for button in buttons]
    assert_actions_fit(page, actions, width)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    bar = actions.bounding_box()
    header = page.locator("main header").first.bounding_box()
    if width >= 992:
        # The side bar: a column beside the list, Add item first, every action labelled.
        assert [box["y"] for box in boxes] == sorted(box["y"] for box in boxes)
        assert bar["x"] >= header["x"] + header["width"]
        add = actions.get_by_role("button", name="Add item", exact=True)
        assert add.bounding_box()["y"] < boxes[0]["y"]
        assert shown_labels(actions) == ["Add", "Hide", "Clear", "Edit", "Delete"]
    else:
        # Icons only: a row under the header on tablets, a full-width bar fixed to the bottom on phones.
        assert [box["x"] for box in boxes] == sorted(box["x"] for box in boxes)
        expect(actions.get_by_role("button", name="Add item", exact=True)).to_be_hidden()
        assert shown_labels(actions) == []
        if width >= 768:
            assert bar["y"] >= header["y"] + header["height"]
            assert bar["y"] + bar["height"] <= page.locator("#items").bounding_box()["y"]
        else:
            assert abs(bar["y"] + bar["height"] - 844) <= 1 and bar["width"] >= width - 1
    # The header and the row above the list no longer carry their own buttons.
    expect(page.locator("header").get_by_role("link", name="Edit list", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="Hide completed", exact=True)).to_have_count(1)

    # Hide completed works from the bar and switches its label.
    completed = page.locator(f'.shopping-item[data-item-id="{done.pk}"]')
    buttons[0].click()
    expect(completed).to_be_hidden()
    toggle = actions.get_by_role("button", name="Show completed", exact=True)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle).to_have_attribute("title", "Show completed")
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
@pytest.mark.parametrize("width", [1440, 768, 390])
def test_list_action_bar_fits_with_german_labels(authenticated_page, user, live_server, settings, width):
    """German labels are the longest; the bar must still fit inside the screen without wrapping, in both toggle
    states. Only the side bar shows them."""
    settings.LANGUAGE_CODE = "de"
    shopping_list = ShoppingList.objects.create(user=user, title="Markt")
    ShoppingItem.objects.create(shopping_list=shopping_list, name="Tofu", checked=True)
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    actions = page.locator("#list-actions")
    expect(actions.get_by_role("button", name="Liste löschen", exact=True)).to_be_visible()
    labels = ["Hinzufügen", "Ausblenden", "Aufräumen", "Bearbeiten", "Löschen"] if width >= 992 else []
    assert shown_labels(actions) == labels
    assert_actions_fit(page, actions, width)
    actions.get_by_role("button", name="Erledigte ausblenden", exact=True).click()
    expect(actions.get_by_role("button", name="Erledigte anzeigen", exact=True)).to_be_visible()
    assert shown_labels(actions) == [label.replace("Ausblenden", "Anzeigen") for label in labels]
    assert_actions_fit(page, actions, width)
