"""Browser tests of choosing the interface language in the account menu, on a wide screen and on a phone."""

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


@pytest.mark.parametrize("width", [390, 1280])
def test_language_is_chosen_in_the_account_menu(authenticated_page, user, live_server, width):
    page = authenticated_page
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(f"{live_server.url}/recipes/")
    account = page.get_by_role("button", name=user.email, exact=True)

    account.click()
    menu = page.locator(".dropdown-menu")
    expect(menu.get_by_role("button", name="English")).to_have_attribute("aria-current", "true")
    if width < 768:
        expect(menu.get_by_role("link", name="Blog", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    menu.get_by_role("button", name="Deutsch").click()

    # The browser asks for English, yet the page stays where it was and is now German.
    expect(page).to_have_url(f"{live_server.url}/recipes/")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    expect(page.get_by_role("heading", name="Rezepte", exact=True)).to_be_visible()

    account.click()
    expect(menu.get_by_role("button", name="Deutsch")).to_have_attribute("aria-current", "true")
    if width < 768:
        expect(menu.get_by_role("link", name="Blog", exact=True)).to_have_attribute(
            "href", "https://mampio.com/de/blog/"
        )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    menu.get_by_role("button", name="English").click()

    expect(page.locator("html")).to_have_attribute("lang", "en")
    expect(page.get_by_role("heading", name="Recipes", exact=True)).to_be_visible()
