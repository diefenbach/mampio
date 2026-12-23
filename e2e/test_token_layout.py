"""Browser tests that showing or hiding the personal token, and copying it, move nothing on the page: the token
box keeps the key's width, the buttons keep their labels' width, and the examples on the help page keep their
line wrapping, on a phone and a wide screen, in English and German."""

import pytest
from playwright.sync_api import Page, expect
from rest_framework.authtoken.models import Token

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

Box = tuple[float, float, float, float]

# Everything that could move when the token is shown: the card, the token box and its buttons, and the visible
# example blocks of the open tab on the help page.
WATCHED = "[data-api-card], [data-api-card] .api-token, [data-api-card] button:not([role=tab]), .tab-pane.active pre, .tab-pane.active .api-facts"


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
@pytest.mark.parametrize("width", [390, 1280])
def test_show_and_hide_move_nothing_on_the_settings_page(authenticated_page, live_server, user, width, language):
    key = Token.objects.create(user=user).key
    page = authenticated_page
    choose_language(page, language)
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{live_server.url}/settings/")
    token = page.locator("#settings-api [data-api-token]")
    toggle = page.locator("#settings-api [data-api-token-toggle]")
    expect(token).to_have_text("•" * len(key))
    hidden = boxes(page)

    toggle.click()
    expect(token).to_have_text(key)
    assert boxes(page) == hidden

    toggle.click()
    expect(token).to_have_text("•" * len(key))
    assert boxes(page) == hidden


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("width", [390, 1280])
def test_show_and_hide_move_nothing_in_any_help_tab(authenticated_page, live_server, user, width, language):
    key = Token.objects.create(user=user).key
    page = authenticated_page
    choose_language(page, language)
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{live_server.url}/help/")
    section = page.locator("#assistants")
    toggle = section.locator("[data-api-token-toggle]")
    expect(section.get_by_role("tab")).to_have_count(7)

    for tab in section.get_by_role("tab").all():
        tab.click()
        expect(tab).to_have_attribute("aria-selected", "true")
        hidden = boxes(page)
        slots = section.locator(".tab-pane.active [data-api-token-slot]")
        toggle.click()
        expect(section.locator("[data-api-token]")).to_have_text(key)
        for slot in slots.all():
            expect(slot).to_have_text(key)
        assert boxes(page) == hidden, tab.inner_text()
        toggle.click()
        expect(section.locator("[data-api-token]")).to_have_text("•" * len(key))
        assert boxes(page) == hidden, tab.inner_text()


@pytest.mark.parametrize("language", ["en", "de"])
def test_copy_keeps_the_button_width(authenticated_page, live_server, user, language):
    Token.objects.create(user=user)
    page = authenticated_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=live_server.url)
    choose_language(page, language)
    page.goto(f"{live_server.url}/settings/")
    copy = page.locator("#settings-api [data-api-copy]")
    copy.scroll_into_view_if_needed()
    before = boxes(page)

    copy.click()
    expect(copy).to_have_attribute("data-copied", "")
    assert boxes(page) == before
