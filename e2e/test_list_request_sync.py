"""Browser tests that adding an item and toggling items cannot overwrite each other's list state.
"""

import pytest
from playwright.sync_api import expect

from list_page import open_item_form
from mampio.models import ShoppingItem, ShoppingList


pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_pending_add_does_not_overwrite_a_later_toggle(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    milk = ShoppingItem.objects.create(shopping_list=shopping_list, name="Milk")
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    open_item_form(page)
    held = []
    page.route(f"**/lists/{shopping_list.pk}/items/", lambda route: held.append(route))

    page.get_by_role("combobox", name="Item", exact=True).fill("Bread")
    page.get_by_role("button", name="Add", exact=True).click()
    expect(page.get_by_role("combobox", name="Item", exact=True)).to_be_disabled()
    assert len(held) == 1
    # The server renders the add response now, while Milk is still open.
    add_response = held[0].fetch()

    milk_card = page.locator(".shopping-item", has_text="Milk")
    milk_card.get_by_role("button", name="Toggle completed").click()
    held[0].fulfill(response=add_response)

    expect(page.locator(".shopping-item", has_text="Bread")).to_be_visible()
    expect(milk_card).to_have_class("shopping-item checked")
    milk.refresh_from_db()
    assert milk.checked


def test_add_during_a_pending_toggle_is_sent_after_it(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    milk = ShoppingItem.objects.create(shopping_list=shopping_list, name="Milk")
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    open_item_form(page)
    held = []
    page.route(f"**/lists/{shopping_list.pk}/items/{milk.pk}/**", lambda route: held.append(route))

    milk_card = page.locator(".shopping-item", has_text="Milk")
    milk_card.get_by_role("button", name="Toggle completed").click()
    page.wait_for_function("() => !!document.querySelector('#items.htmx-request')")
    page.get_by_role("combobox", name="Item", exact=True).fill("Bread")
    page.get_by_role("button", name="Add", exact=True).click()
    assert len(held) == 1
    held[0].continue_()

    expect(page.locator(".shopping-item", has_text="Bread")).to_be_visible()
    expect(milk_card).to_have_class("shopping-item checked")
    assert list(shopping_list.items.values_list("name", "checked").order_by("name")) == [
        ("Bread", False), ("Milk", True),
    ]


def test_quick_taps_on_several_items_are_all_saved(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    for name in ("Milk", "Bread", "Eggs"):
        ShoppingItem.objects.create(shopping_list=shopping_list, name=name)
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    held = []
    page.route("**/toggle/", lambda route: held.append(route) if not held else route.continue_())

    with page.expect_request("**/toggle/"):
        page.get_by_role("button", name="Milk", exact=True).click()
    page.get_by_role("button", name="Bread", exact=True).click()
    page.get_by_role("button", name="Eggs", exact=True).click()
    held[0].continue_()

    expect(page.locator(".shopping-item.checked")).to_have_count(3)
    assert shopping_list.items.filter(checked=True).count() == 3


def test_tapping_an_item_again_while_it_is_pending_keeps_it_completed(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    milk = ShoppingItem.objects.create(shopping_list=shopping_list, name="Milk")
    ShoppingItem.objects.create(shopping_list=shopping_list, name="Bread")
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    held = []
    page.route("**/toggle/", lambda route: held.append(route) if not held else route.continue_())

    with page.expect_request("**/toggle/"):
        page.get_by_role("button", name="Milk", exact=True).click()
    page.get_by_role("button", name="Milk", exact=True).click()
    # Sent last, so once Bread is completed the second tap on Milk has been answered too.
    page.get_by_role("button", name="Bread", exact=True).click()
    held[0].continue_()

    expect(page.locator(".shopping-item.checked", has_text="Bread")).to_be_visible()
    expect(page.locator(".shopping-item", has_text="Milk")).to_have_class("shopping-item checked")
    milk.refresh_from_db()
    assert milk.checked


def test_add_waits_behind_several_toggles_and_is_sent_once(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    for name in ("Milk", "Eggs", "Salt"):
        ShoppingItem.objects.create(shopping_list=shopping_list, name=name)
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    open_item_form(page)
    held = []
    page.route("**/toggle/", lambda route: held.append(route) if not held else route.continue_())

    with page.expect_request("**/toggle/"):
        page.get_by_role("button", name="Milk", exact=True).click()
    page.get_by_role("button", name="Eggs", exact=True).click()
    page.get_by_role("combobox", name="Item", exact=True).fill("Bread")
    page.get_by_label("Quantity", exact=True).fill("1")
    page.get_by_role("button", name="Add", exact=True).dblclick()
    page.get_by_role("button", name="Salt", exact=True).click()
    held[0].continue_()

    # Salt was tapped after the double click on Add; it must not get stuck behind the repeated add.
    expect(page.locator(".shopping-item.checked")).to_have_count(3)
    assert list(shopping_list.items.values_list("name", "quantity", "checked").order_by("name")) == [
        ("Bread", "1", False), ("Eggs", "", True), ("Milk", "", True), ("Salt", "", True),
    ]


def test_failed_tap_stays_reported_when_a_waiting_tap_succeeds(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    for name in ("Milk", "Bread"):
        ShoppingItem.objects.create(shopping_list=shopping_list, name=name)
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    held = []
    page.route("**/toggle/", lambda route: held.append(route) if not held else route.continue_())

    with page.expect_request("**/toggle/"):
        page.get_by_role("button", name="Milk", exact=True).click()
    page.get_by_role("button", name="Bread", exact=True).click()
    held[0].fulfill(status=500, body="Failed")

    expect(page.locator(".shopping-item.checked", has_text="Bread")).to_be_visible()
    expect(page.locator("#save-error")).to_be_visible()
    page.get_by_role("button", name="Milk", exact=True).click()
    expect(page.locator(".shopping-item.checked")).to_have_count(2)
    expect(page.locator("#save-error")).to_be_hidden()
