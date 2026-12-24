"""Browser tests that copying the new personal token moves nothing on the page: the buttons keep their labels' width,
in English and German."""

import pytest
from playwright.sync_api import Page, expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

Box = tuple[float, float, float, float]

# Everything that could move when the label changes: the card, the token box and its buttons.
WATCHED = "[data-api-card], [data-api-card] .api-token, [data-api-card] button"


def boxes(page: Page) -> list[Box]:
    """Return the page-relative boxes of every visible watched element, so scrolling does not count as a move."""
    return page.evaluate(
        """selector => [...document.querySelectorAll(selector)]
          .filter(element => element.offsetParent !== null)
          .map(element => { const r = element.getBoundingClientRect(); return [r.x, r.y + scrollY, r.width, r.height]; })""",
        WATCHED,
    )


def choose_language(page: Page, language: str) -> None:
    page.context.add_cookies([{"name": "django_language", "value": language, "url": page.url}])


@pytest.mark.parametrize("language", ["en", "de"])
def test_copy_keeps_the_button_width(authenticated_page, live_server, language):
    page = authenticated_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=live_server.url)
    choose_language(page, language)
    page.goto(f"{live_server.url}/settings/")
    page.locator("#settings-api button[value=create]").click()
    copy = page.locator("#settings-api [data-api-copy]")
    copy.scroll_into_view_if_needed()
    before = boxes(page)

    copy.click()
    expect(copy).to_have_attribute("data-copied", "")
    assert boxes(page) == before
