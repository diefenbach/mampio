"""Browser tests of the help page: it opens from the user menu, its connection instructions show one client at a
time and remember the last one, and they contain the token only while it is revealed."""

import re

import pytest
from playwright.sync_api import expect
from rest_framework.authtoken.models import Token

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

CLIENTS = [
    "Claude (web & phone)",
    "Claude Code",
    "Claude Desktop",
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
    expect(section.get_by_role("tab", name="Claude (web & phone)")).to_have_attribute("aria-selected", "true")
    expect(section.get_by_role("tabpanel")).to_have_count(1)
    expect(section.get_by_role("tabpanel")).to_contain_text("Add custom connector")

    section.get_by_role("tab", name="Codex").click()
    expect(section.get_by_role("tabpanel")).to_have_count(1)
    expect(section.get_by_role("tabpanel")).to_contain_text("codex mcp add")

    page.reload()
    expect(section.get_by_role("tab", name="Codex")).to_have_attribute("aria-selected", "true")
    expect(section.get_by_role("tabpanel")).to_have_count(1)
    expect(section.get_by_role("tabpanel")).to_contain_text("codex mcp add")


def test_snippets_contain_the_token_only_while_it_is_revealed(authenticated_page, live_server, user):
    key = Token.objects.create(user=user).key
    page = authenticated_page
    page.goto(f"{live_server.url}/help/")
    section = page.locator("#assistants")
    snippet = section.locator("#api-snippet-claude-web-header")
    expect(snippet).to_contain_text("Bearer <your-token>")
    expect(section.locator("[data-api-token]")).not_to_contain_text(key)

    section.get_by_role("button", name="Show").click()
    expect(snippet).to_contain_text(f"Bearer {key}")
    expect(section.locator("[data-api-token]")).to_have_text(key)

    section.get_by_role("button", name="Hide").click()
    expect(snippet).to_contain_text("Bearer <your-token>")
    expect(snippet).not_to_contain_text(key)


def test_without_a_token_the_help_page_leads_to_the_settings(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/help/")

    page.get_by_role("link", name="Create or show your token in Settings").click()

    expect(page.locator("#settings-api").get_by_role("button", name="Create token")).to_be_visible()
