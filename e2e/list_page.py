"""Helpers for browser tests on a shopping list page."""

from playwright.sync_api import Page, expect


def open_item_form(page: Page) -> None:
    """Open the add-item form, which starts collapsed: the side bar's "Add item" from 992 px, its own button below."""
    page.locator("[data-open-item-form], .item-form-toggle-open").locator("visible=true").first.click()
    expect(page.get_by_role("combobox", name="Item", exact=True)).to_be_visible()
