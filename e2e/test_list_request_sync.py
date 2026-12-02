"""Browser tests that adding an item and toggling items cannot overwrite each other's list state.
"""

import pytest
from playwright.sync_api import expect

from mampio.models import ShoppingItem, ShoppingList


pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.parametrize("hide_completed", [False, True])
def test_pending_add_does_not_overwrite_a_later_toggle(authenticated_page, user, live_server, hide_completed):
    shopping_list = ShoppingList.objects.create(user=user, title="Market", hide_completed_items=hide_completed)
    milk = ShoppingItem.objects.create(shopping_list=shopping_list, name="Milk")
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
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
    if page.evaluate("() => !!document.querySelector('#items .htmx-request')"):
        # The toggle was sent at once: let it finish before the older add response arrives.
        expect(milk_card).to_have_class("shopping-item checked")
    held[0].fulfill(response=add_response)

    expect(page.locator(".shopping-item", has_text="Bread")).to_be_visible()
    page.wait_for_function("() => !document.querySelector('.htmx-request')")
    milk.refresh_from_db()
    expect(milk_card).to_have_class("shopping-item checked" if milk.checked else "shopping-item")
    if hide_completed:
        expect(milk_card).to_be_hidden() if milk.checked else expect(milk_card).to_be_visible()


def test_add_during_a_pending_toggle_is_sent_after_it(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    milk = ShoppingItem.objects.create(shopping_list=shopping_list, name="Milk")
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    held = []
    page.route(f"**/lists/{shopping_list.pk}/items/{milk.pk}/**", lambda route: held.append(route))

    milk_card = page.locator(".shopping-item", has_text="Milk")
    milk_card.get_by_role("button", name="Toggle completed").click()
    page.wait_for_function("() => !!document.querySelector('#items .htmx-request')")
    page.get_by_role("combobox", name="Item", exact=True).fill("Bread")
    page.get_by_role("button", name="Add", exact=True).click()
    assert len(held) == 1
    held[0].continue_()

    expect(page.locator(".shopping-item", has_text="Bread")).to_be_visible()
    expect(milk_card).to_have_class("shopping-item checked")
    assert list(shopping_list.items.values_list("name", "checked").order_by("name")) == [
        ("Bread", False), ("Milk", True),
    ]
