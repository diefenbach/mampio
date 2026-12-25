"""Browser tests of the add-item form on a shopping list: collapsed to an "Add item" button with JavaScript, open
without it, and open across adds and errors.
"""

import pytest
from playwright.sync_api import expect

from list_page import open_item_form
from mampio.models import ShoppingList
from mampio.services import create_item

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.parametrize("width", [1440, 390])
def test_add_item_form_starts_collapsed_and_stays_open_across_adds(authenticated_page, user, live_server, width):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    name = page.get_by_role("combobox", name="Item", exact=True)
    expect(name).to_be_hidden()

    open_item_form(page)
    expect(name).to_be_focused()
    for item in ["Rice", "Tofu"]:
        name.fill(item)
        page.get_by_role("button", name="Add", exact=True).click()
        expect(page.locator(".shopping-item")).to_contain_text([item] if item == "Rice" else ["Rice", "Tofu"])
        expect(name).to_be_visible()
        expect(name).to_have_value("")
    assert list(shopping_list.items.values_list("name", flat=True).order_by("name")) == ["Rice", "Tofu"]


def test_add_item_form_is_open_without_javascript(browser, live_server, user):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    context = browser.new_context(java_script_enabled=False, viewport={"width": 390, "height": 844})
    page = context.new_page()
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    expect(page.get_by_label("Item", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Add", exact=True)).to_be_visible()
    context.close()


def test_add_item_form_stays_open_when_it_shows_errors(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    create_item(shopping_list, name="Milk", quantity="1 " + "a" * 98)
    page = authenticated_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    open_item_form(page)
    page.get_by_role("combobox", name="Item", exact=True).fill("Milk")
    page.locator('#item-form input[name="quantity"]').fill("1 " + "b" * 98)
    page.get_by_role("button", name="Add", exact=True).click()
    expect(page.locator("#item-form")).to_contain_text("The combined quantity exceeds 100 characters.")
    # The form stays open to show the error.
    expect(page.get_by_role("combobox", name="Item", exact=True)).to_be_visible()
