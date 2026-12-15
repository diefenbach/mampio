"""Browser tests of choosing the interface language on the settings page, on a wide screen and on a phone."""

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.parametrize("width", [390, 1280])
def test_language_is_chosen_on_the_settings_page(authenticated_page, live_server, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/settings/")
    card = page.locator("section", has=page.get_by_role("heading", name="Language"))

    expect(card.get_by_role("button", name="English")).to_have_attribute("aria-current", "true")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    card.get_by_role("button", name="Deutsch").click()

    # The browser asks for English, yet the page stays where it was and is now German.
    expect(page).to_have_url(f"{live_server.url}/settings/")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    expect(page.get_by_role("heading", name="Einstellungen", exact=True)).to_be_visible()
    card = page.locator("section", has=page.get_by_role("heading", name="Sprache"))
    expect(card.get_by_role("button", name="Deutsch")).to_have_attribute("aria-current", "true")
    expect(page.locator("footer").get_by_role("link", name="Blog", exact=True)).to_have_attribute(
        "href", "https://mampio.com/de/blog/"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    card.get_by_role("button", name="English").click()

    expect(page.locator("html")).to_have_attribute("lang", "en")
    expect(page.get_by_role("heading", name="Settings", exact=True)).to_be_visible()
