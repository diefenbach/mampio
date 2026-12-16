"""Browser tests of the API card on the settings page: creating, revealing, copying, replacing and deleting the
personal token, and the connection instructions that show one client at a time, remember the last one, and
contain the token only once it is revealed."""

import pytest
from playwright.sync_api import expect
from rest_framework.authtoken.models import Token

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

CLIENTS = ["Claude Code", "Claude Desktop", "Codex", "ChatGPT", "Other MCP client", "REST API"]


def test_new_token_is_shown_hidden_again_and_copied(authenticated_page, live_server, user):
    page = authenticated_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=live_server.url)
    page.goto(f"{live_server.url}/settings/")
    card = page.locator("#settings-api")

    card.get_by_role("button", name="Create token", exact=True).click()
    expect(card.get_by_role("button", name="Delete token")).to_be_visible()
    key = Token.objects.get(user=user).key
    expect(card.locator("[data-api-token]")).to_have_text(key)

    card.get_by_role("button", name="Hide").click()
    expect(card.locator("[data-api-token]")).not_to_contain_text(key)
    expect(card.get_by_role("button", name="Show")).to_be_visible()

    card.get_by_role("button", name="Copy", exact=True).first.click()
    expect(card.get_by_role("button", name="Copied")).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == key


def test_a_new_token_replaces_the_old_one_and_delete_removes_it(authenticated_page, live_server, user):
    old = Token.objects.create(user=user).key
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    card = page.locator("#settings-api")
    expect(card).to_contain_text("stops working at once")

    card.get_by_role("button", name="Create new token").click()
    # The masked token never shows the old key, so wait for the card that comes back revealed before the test
    # thread reads the database, which it shares with the live server's request.
    expect(card).to_have_attribute("data-revealed", "")
    expect(card.locator("[data-api-token]")).not_to_have_text(old)
    expect(card.locator("[data-api-token]")).to_have_text(Token.objects.get(user=user).key)

    card.get_by_role("button", name="Delete token").click()
    expect(card.get_by_role("button", name="Create token", exact=True)).to_be_visible()
    assert not Token.objects.filter(user=user).exists()


def test_only_one_client_is_shown_and_the_choice_is_remembered(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    card = page.locator("#settings-api")
    expect(card.get_by_role("tab")).to_have_text(CLIENTS)
    expect(card.get_by_role("tab", name="Claude Code")).to_have_attribute("aria-selected", "true")
    expect(card.get_by_role("tabpanel")).to_have_count(1)
    expect(card.get_by_role("tabpanel")).to_contain_text("claude mcp add")

    card.get_by_role("tab", name="Codex").click()
    expect(card.get_by_role("tabpanel")).to_have_count(1)
    expect(card.get_by_role("tabpanel")).to_contain_text("codex mcp add")

    page.reload()
    expect(card.get_by_role("tab", name="Codex")).to_have_attribute("aria-selected", "true")
    expect(card.get_by_role("tabpanel")).to_have_count(1)
    expect(card.get_by_role("tabpanel")).to_contain_text("codex mcp add")


def test_snippets_contain_the_token_only_while_it_is_revealed(authenticated_page, live_server, user):
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    card = page.locator("#settings-api")
    snippet = card.locator("#api-snippet-claude-code")
    expect(snippet).to_contain_text("Bearer <your-token>")

    card.get_by_role("button", name="Create token", exact=True).click()
    expect(card.get_by_role("button", name="Delete token")).to_be_visible()
    key = Token.objects.get(user=user).key
    expect(snippet).to_contain_text(f"Bearer {key}")

    card.get_by_role("button", name="Hide").click()
    expect(snippet).to_contain_text("Bearer <your-token>")
    expect(snippet).not_to_contain_text(key)
