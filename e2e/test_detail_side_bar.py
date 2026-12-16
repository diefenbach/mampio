"""Browser tests of the list and recipe detail pages' actions as the side bar from 992 px, and of the list's
"Add item" there.
"""

import re

import pytest
from playwright.sync_api import expect

from mampio.models import ShoppingList
from mampio.services import create_item, create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

WIDE, PHONE = 1440, 390


@pytest.mark.parametrize("page_kind", ["list", "recipe"])
def test_detail_pages_show_their_actions_as_the_side_bar(authenticated_page, user, live_server, page_kind):
    if page_kind == "list":
        obj = ShoppingList.objects.create(user=user, title="Market")
        actions_id, edit = "#list-actions", "Edit list"
    else:
        obj = create_recipe(user, title="Soup", steps=["Cook"])
        actions_id, edit = "#recipe-actions", "Edit recipe"
    page = authenticated_page
    page.set_viewport_size({"width": WIDE, "height": 844})
    page.goto(f"{live_server.url}/{page_kind}s/{obj.pk}/")
    actions = page.locator(actions_id)
    header = page.locator("main header").first.bounding_box()
    box = actions.bounding_box()
    assert box["x"] >= header["x"] + header["width"]
    assert box["height"] > box["width"]  # a column, not a row
    expect(actions.get_by_role("link", name=edit, exact=True)).to_be_visible()

    page.set_viewport_size({"width": PHONE, "height": 844})
    box = actions.bounding_box()
    assert abs(box["y"] + box["height"] - 844) <= 1 and box["width"] >= PHONE - 1


def test_list_side_bar_add_toggles_the_add_item_form(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    page.set_viewport_size({"width": WIDE, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    add = page.locator("#list-actions").get_by_role("button", name="Add item", exact=True)
    name = page.get_by_role("combobox", name="Item", exact=True)
    expect(add).to_have_attribute("aria-expanded", "false")
    expect(name).to_be_hidden()
    # The side bar's button replaces the collapsed form's own one.
    expect(page.locator(".item-form-toggle")).to_be_hidden()

    add.click()
    expect(name).to_be_focused()
    expect(add).to_have_attribute("aria-expanded", "true")
    add.click()
    expect(name).to_be_hidden()
    expect(add).to_have_attribute("aria-expanded", "false")

    add.click()
    page.locator(".item-form-toggle-close").click()
    expect(name).to_be_hidden()
    expect(add).to_have_attribute("aria-expanded", "false")


def test_list_side_bar_follows_htmx_updates(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    item = create_item(shopping_list, name="Rice")
    page = authenticated_page
    page.set_viewport_size({"width": WIDE, "height": 844})
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/")
    actions = page.locator("#list-actions")
    clear = actions.get_by_role("button", name="Delete completed", exact=True)
    expect(clear).to_be_disabled()

    page.locator(f"#item-{item.pk}-title").click()
    expect(clear).to_be_enabled()
    actions.get_by_role("button", name="Hide completed", exact=True).click()
    toggle = actions.get_by_role("button", name="Show completed", exact=True)
    expect(toggle).to_have_attribute("title", "Show completed")
    expect(toggle.locator(".bi")).to_have_class(re.compile(r"\bbi-eye\b"))
    header = page.locator("main header").first.bounding_box()
    assert actions.bounding_box()["x"] >= header["x"] + header["width"]
