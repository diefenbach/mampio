"""Browser tests that an editor swapped out by HTMX leaves nothing behind in the page's memory."""

import re

import pytest
from playwright.sync_api import Page, expect

from mampio.services import create_recipe

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def open_editor(page: Page) -> None:
    page.get_by_role("link", name="Edit recipe", exact=True).click()
    expect(page.get_by_role("heading", name="Edit recipe", exact=True)).to_be_visible()


def leave_editor(page: Page) -> None:
    page.get_by_role("link", name="Back", exact=True).click()
    expect(page.get_by_role("heading", name="Curry", exact=True)).to_be_visible()


def test_closed_editors_are_garbage_collected(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Curry")
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    page.evaluate("window.closedEditors = []")
    for _ in range(4):
        open_editor(page)
        page.evaluate("closedEditors.push(new WeakRef(document.getElementById('recipe-editor-form')))")
        leave_editor(page)

    browser_tools = page.context.new_cdp_session(page)
    browser_tools.send("HeapProfiler.collectGarbage")

    # HTMX and the browser may still hold the latest one; the earlier ones must be gone.
    assert page.evaluate("closedEditors.slice(0, -1).filter((form) => form.deref()).length") == 0


def test_the_image_preview_is_released_when_the_editor_closes(authenticated_page, user, live_server):
    recipe = create_recipe(user, title="Curry")
    page = authenticated_page
    page.goto(f"{live_server.url}/recipes/{recipe.pk}/")
    open_editor(page)
    page.get_by_label("Image", exact=True).set_input_files(
        {"name": "new.png", "mimeType": "image/png", "buffer": b"image bytes"}
    )
    preview = page.locator("[data-image-preview-img]")
    expect(preview).to_have_attribute("src", re.compile("^blob:"))
    url = preview.get_attribute("src")
    is_readable = "url => fetch(url).then(() => true, () => false)"
    assert page.evaluate(is_readable, url) is True

    page.once("dialog", lambda dialog: dialog.accept())
    leave_editor(page)

    assert page.evaluate(is_readable, url) is False
