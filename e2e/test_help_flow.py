"""Browser tests of the help page: it opens from the user menu, its connection instructions show one client at a
time and remember the last one."""

import re

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

CLIENTS = [
    "Claude (web, desktop & phone)",
    "Claude Code",
    "Codex",
    "ChatGPT",
    "Other MCP client",
    "REST API",
]


def test_help_opens_from_the_user_menu(authenticated_page, user):
    page = authenticated_page

    page.get_by_role("button", name=user.email, exact=True).click()
    page.locator(".dropdown-menu").get_by_role("link", name="Help").click()

    expect(page).to_have_url(re.compile(r"/help/$"))
    expect(page.get_by_role("heading", name="Help", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Connect an AI assistant")).to_be_visible()


def test_only_one_client_is_shown_and_the_choice_is_remembered(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/help/")
    section = page.locator("#assistants")
    expect(section.get_by_role("tab")).to_have_text(CLIENTS)
    expect(section.get_by_role("tab", name="Claude (web, desktop & phone)")).to_have_attribute("aria-selected", "true")
    expect(section.get_by_role("tabpanel")).to_have_count(1)
    expect(section.get_by_role("tabpanel")).to_contain_text("Add custom connector")

    section.get_by_role("tab", name="Codex").click()
    expect(section.get_by_role("tabpanel")).to_have_count(1)
    expect(section.get_by_role("tabpanel")).to_contain_text("codex mcp add")

    page.reload()
    expect(section.get_by_role("tab", name="Codex")).to_have_attribute("aria-selected", "true")
    expect(section.get_by_role("tabpanel")).to_have_count(1)
    expect(section.get_by_role("tabpanel")).to_contain_text("codex mcp add")


def test_the_choice_is_forgotten_with_the_browser_session(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/help/")
    page.locator("#assistants").get_by_role("tab", name="Codex").click()
    expect(page.locator("#assistants").get_by_role("tabpanel")).to_contain_text("codex mcp add")

    # Local storage outlives the browser session, session storage does not.
    assert page.evaluate("Object.values(localStorage)") == []


def test_a_choice_stored_for_good_by_an_earlier_version_is_removed_on_any_page(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    page.evaluate("localStorage.setItem('mampio.apiClient', 'codex')")

    page.goto(f"{live_server.url}/")

    page.wait_for_function("localStorage.getItem('mampio.apiClient') === null", timeout=5000)


def test_without_a_token_the_help_page_leads_to_the_settings(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/help/")

    page.get_by_role("link", name="Create your token in Settings").click()

    expect(page.locator("#settings-api").get_by_role("button", name="Create token")).to_be_visible()
