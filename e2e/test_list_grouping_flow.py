"""Browser test of the grouped shopping list: completing an item moves it down and marks a finished department."""

import pytest
from playwright.sync_api import expect

from mampio.services import create_shopping_list


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_completing_items_regroups_the_list(authenticated_page, user, live_server):
    shopping_list = create_shopping_list(
        user,
        title="Week",
        date="2026-11-29",
        items=[
            {"name": "Tomaten", "department": "produce"},
            {"name": "Zwiebeln", "department": "produce"},
            {"name": "Hafermilch", "department": "dairy"},
        ],
    )
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    produce = page.locator('.department-group[data-department="produce"]')
    dairy = page.locator('.department-group[data-department="dairy"]')
    expect(produce.locator(".item-name")).to_have_text(["Tomaten", "Zwiebeln"])

    produce.locator(".shopping-item", has_text="Tomaten").get_by_role("button", name="Toggle completed").click()
    expect(produce.locator(".item-name")).to_have_text(["Zwiebeln", "Tomaten"])
    expect(produce.locator(".shopping-item.checked")).to_have_count(1)

    expect(dairy.locator(".department-done")).to_have_count(0)
    dairy.locator(".shopping-item", has_text="Hafermilch").get_by_role("button", name="Toggle completed").click()
    expect(dairy.locator(".department-done")).to_be_visible()

    page.get_by_role("button", name="Hide completed").click()
    expect(dairy).to_be_hidden()
    expect(produce.locator(".item-name:visible")).to_have_text(["Zwiebeln"])
