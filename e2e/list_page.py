"""Helpers for browser tests on a shopping list page."""

from playwright.sync_api import Page, expect


def open_item_form(page: Page) -> None:
    """Open the add-item form, which starts collapsed to its "Add item" button."""
    page.locator(".item-form-toggle-open").click()
    expect(page.get_by_role("combobox", name="Item", exact=True)).to_be_visible()
