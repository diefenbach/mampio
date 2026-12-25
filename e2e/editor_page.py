"""Helpers for browser tests of the editors: the visible action area is the side bar from 992 px and the change
pill below that.
"""

from playwright.sync_api import Locator, Page


def editor_actions(page: Page) -> Locator:
    """The editor's visible action area (the pill shows only once something changed)."""
    return page.locator(".editor-side-actions, .editor-change-pill").locator("visible=true")


def save_button(page: Page, name: str = "Save") -> Locator:
    """The visible Save (or Create) button of the editor."""
    return editor_actions(page).get_by_role("button", name=name, exact=True)


def discard_button(page: Page) -> Locator:
    """The visible Discard control: a link in the side bar, a button in the pill."""
    area = editor_actions(page)
    return area.get_by_role("link", name="Discard", exact=True).or_(area.get_by_role("button", name="Discard", exact=True))
