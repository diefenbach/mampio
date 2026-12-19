"""Browser tests of the shopping list editor: draft, discard, save, validation, delete, and scroll
position.
"""

import re

import pytest
from playwright.sync_api import expect

from editor_page import discard_button, save_button
from list_page import open_item_form
from mampio.models import ShoppingItem, ShoppingList


def wait_for_editor_swap(page):
    page.wait_for_function("!document.querySelector('.htmx-settling')")
    page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390])
def test_list_editor_draft_discard_save_and_shopping_controls(authenticated_page, user, live_server, width):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    onion = ShoppingItem.objects.create(shopping_list=shopping_list, name="Onion", quantity="1", position=1, checked=True)
    ShoppingItem.objects.create(shopping_list=shopping_list, name="Carrot", position=2)
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    detail = f"{live_server.url}/lists/{shopping_list.pk}/"
    page.goto(detail)
    page.evaluate("window.listEditorSentinel = true")
    expect(page.get_by_role("button", name="Edit", exact=True)).to_have_count(0)
    page.get_by_role("link", name="Edit list", exact=True).click()
    expect(page).to_have_url(detail + "edit/")
    wait_for_editor_swap(page)
    assert page.evaluate("window.scrollY") == 0
    page.get_by_label("Title", exact=True).fill("Discarded title")
    rows = page.locator('[data-editor-lines="items"] .editor-line:not([hidden])')
    rows.first.get_by_role("button", name="Remove item", exact=True).click()
    # Discard resets the editor in place; the back link then leaves without asking.
    discard_button(page).click()
    expect(page).to_have_url(detail + "edit/")
    expect(page.get_by_label("Title", exact=True)).to_have_value("Market")
    expect(rows).to_have_count(2)
    page.locator(".list-back-button").click()
    expect(page).to_have_url(detail)
    wait_for_editor_swap(page)
    assert page.evaluate("window.scrollY") == 0
    assert ShoppingList.objects.get(pk=shopping_list.pk).title == "Market"
    assert shopping_list.items.count() == 2
    page.get_by_role("link", name="Edit list", exact=True).click()
    page.get_by_label("Title", exact=True).fill("Weekly market")
    page.get_by_label("Date", exact=True).fill("2026-11-12")
    page.locator(".list-icon-choice").filter(has=page.get_by_role("radio", name="Flower", exact=True)).click()
    expect(page.get_by_role("radio", name="Flower", exact=True)).to_be_checked()
    rows.first.get_by_label("Item", exact=True).fill("Red onion")
    rows.first.get_by_label("Quantity", exact=True).fill("2")
    rows.nth(1).get_by_role("button", name="Remove item", exact=True).click()
    page.get_by_role("button", name="Add item", exact=True).first.click()
    rows.last.get_by_label("Item", exact=True).fill("Salt")
    rows.last.get_by_label("Quantity", exact=True).fill("1 tsp")
    rows.last.get_by_role("button", name="Move up", exact=True).click()
    assert shopping_list.items.get(pk=onion.pk).name == "Onion"
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    save_button(page).click()
    expect(page).to_have_url(detail)
    expect(page.get_by_role("heading", name="Weekly market", exact=True)).to_be_visible()
    assert page.evaluate("window.listEditorSentinel") is True
    assert list(shopping_list.items.values_list("name", "quantity")) == [("Salt", "1 tsp"), ("Red onion", "2")]
    onion.refresh_from_db()
    assert onion.checked
    shopping_list.refresh_from_db()
    assert shopping_list.date.isoformat() == "2026-11-12" and shopping_list.icon == "flower"
    page.get_by_role("button", name="Hide completed", exact=True).click()
    expect(page.locator(".shopping-item", has_text="Red onion")).to_be_hidden()
    page.get_by_role("button", name="Show completed", exact=True).click()
    page.locator(".shopping-item", has_text="Red onion").get_by_role("button", name="Toggle completed", exact=True).click()
    expect(page.locator(".shopping-item", has_text="Red onion")).not_to_have_class(re.compile(r"checked"))
    open_item_form(page)
    page.get_by_role("combobox", name="Item", exact=True).fill("Bread")
    page.get_by_role("button", name="Add", exact=True).click()
    expect(page.locator(".shopping-item", has_text="Bread")).to_be_visible()
    page.get_by_role("link", name="Edit list", exact=True).click()
    expect(page).to_have_url(detail + "edit/")
    page.go_back()
    expect(page).to_have_url(detail)
    expect(page.get_by_role("button", name="Hide completed", exact=True)).to_be_visible()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_list_editor_validation_and_delete_confirmation(authenticated_page, user, live_server):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    ShoppingItem.objects.create(shopping_list=shopping_list, name="Onion")
    page = authenticated_page
    detail = f"{live_server.url}/lists/{shopping_list.pk}/"
    page.goto(detail + "edit/")
    page.get_by_label("Title", exact=True).fill("")
    page.locator("#list-editor-form").evaluate("form => { form.noValidate = true; }")
    save_button(page).click()
    expect(page.get_by_role("alert")).to_contain_text("Your changes have not been saved.")
    expect(page.get_by_label("Item", exact=True)).to_have_value("Onion")
    assert ShoppingList.objects.get(pk=shopping_list.pk).title == "Market"
    page.get_by_label("Title", exact=True).fill("Unsaved title")
    page.get_by_role("button", name="Delete list", exact=True).click()
    modal = page.get_by_role("dialog", name="Delete list?", exact=True)
    expect(modal).to_be_visible()
    modal.get_by_role("button", name="Cancel", exact=True).click()
    expect(modal).to_be_hidden()
    assert ShoppingList.objects.filter(pk=shopping_list.pk).exists()
    page.get_by_role("button", name="Delete list", exact=True).click()
    modal.get_by_role("button", name="Delete permanently", exact=True).click()
    expect(page).to_have_url(f"{live_server.url}/lists/")
    assert not ShoppingList.objects.filter(pk=shopping_list.pk).exists()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("width", [1280, 390])
@pytest.mark.parametrize("action", ["save", "back"])
def test_list_editor_opens_at_the_top_and_save_or_back_keep_the_scroll(authenticated_page, user, live_server, width, action):
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    for index in range(16):
        ShoppingItem.objects.create(shopping_list=shopping_list, name=f"Article {index}", position=index)
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    detail = f"{live_server.url}/lists/{shopping_list.pk}/"
    page.goto(detail)
    page.evaluate("window.scrollTo({top: 400, behavior: 'instant'})")
    assert page.evaluate("window.scrollY") > 0
    page.get_by_role("link", name="Edit list", exact=True).click()
    expect(page).to_have_url(detail + "edit/")
    wait_for_editor_swap(page)
    # The edit button sits in the bottom action bar: the editor opens at its heading.
    assert page.evaluate("window.scrollY") == 0
    if action == "save":
        # A change without moving the page: Save stays disabled until something changed.
        page.get_by_label("Title", exact=True).evaluate(
            "field => { field.value = 'Weekly market'; field.dispatchEvent(new Event('input', {bubbles: true})); }"
        )
    page.evaluate("window.scrollTo({top: 80, behavior: 'instant'})")
    before = page.evaluate("window.scrollY")
    if action == "save":
        save_button(page).click()
    else:
        page.locator(".list-back-button").click()
    expect(page).to_have_url(detail)
    wait_for_editor_swap(page)
    assert abs(page.evaluate("window.scrollY") - before) < 1


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_edit_mode_toggle_matches_editing_state_after_history_navigation(authenticated_page, user, live_server):
    """Body keeps its editing class across history and main swaps; a newly rendered toggle must reflect it."""
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    page = authenticated_page
    overview = f"{live_server.url}/lists/"
    editor = f"{live_server.url}/lists/{shopping_list.pk}/edit/?return_to=overview"
    page.goto(editor)
    page.locator(".list-back-button").click()
    expect(page).to_have_url(overview)
    page.locator("[data-edit-toggle]").click()
    expect(page.locator("body")).to_have_class(re.compile(r"\bediting\b"))
    page.go_back()
    expect(page).to_have_url(editor)
    page.locator(".list-back-button").click()
    expect(page).to_have_url(overview)
    wait_for_editor_swap(page)

    toggle = page.locator("[data-edit-toggle]")
    edit_link = page.locator(".card-footer.edit-only").get_by_role("link", name="Edit", exact=True)
    expect(page.locator("body")).to_have_class(re.compile(r"\bediting\b"))
    expect(edit_link).to_be_visible()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle).to_have_attribute("aria-label", "Done")
    expect(toggle.locator(".btn-label")).to_have_text("Done")
    expect(toggle.locator("i")).to_have_class(re.compile(r"\bbi-check-lg\b"))

    toggle.click()
    expect(page.locator("body")).not_to_have_class(re.compile(r"\bediting\b"))
    expect(edit_link).to_be_hidden()
    expect(toggle).to_have_attribute("aria-pressed", "false")
    expect(toggle).to_have_attribute("aria-label", "Edit")
    expect(toggle.locator("i")).to_have_class(re.compile(r"\bbi-pencil\b"))


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_list_editor_suggests_saved_articles_in_existing_and_new_rows(authenticated_page, user, live_server):
    user.articles.create(name="Avocado")
    user.articles.create(name="Banana")
    shopping_list = ShoppingList.objects.create(user=user, title="Market")
    ShoppingItem.objects.create(shopping_list=shopping_list, name="Carrot", position=1)
    page = authenticated_page
    page.goto(f"{live_server.url}/lists/{shopping_list.pk}/edit/")
    wait_for_editor_swap(page)
    rows = page.locator('[data-editor-lines="items"] .editor-line:not([hidden])')

    name = rows.first.get_by_role("combobox", name="Item")
    name.fill("avo")
    suggestions = rows.first.get_by_role("listbox", name="Articles")
    expect(suggestions.get_by_role("option")).to_have_text(["Avocado"])
    suggestions.get_by_role("option", name="Avocado").click()
    expect(name).to_have_value("Avocado")
    expect(suggestions).to_be_hidden()

    page.get_by_role("button", name="Add item", exact=True).first.click()
    new_name = rows.last.get_by_role("combobox", name="Item")
    new_name.fill("ban")
    new_name.press("ArrowDown")
    new_name.press("Enter")
    expect(new_name).to_have_value("Banana")
    save_button(page).click()
    expect(page).to_have_url(f"{live_server.url}/lists/{shopping_list.pk}/")
    assert list(shopping_list.items.order_by("position").values_list("name", flat=True)) == ["Avocado", "Banana"]
