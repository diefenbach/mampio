"""Browser tests of the API card on the settings page: creating, copying, replacing and deleting the
personal token. The connection instructions on the help page are in test_help_flow.py."""

import pytest
from django.contrib.sessions.models import Session
from playwright.sync_api import expect

from accounts.models import ApiToken
from mampio.tests.tokens import token_for

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def api_accepts(key: str) -> bool:
    return ApiToken.user_for_key(key) is not None


def test_a_new_token_is_shown_and_copied_and_gone_after_a_reload(authenticated_page, live_server):
    page = authenticated_page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=live_server.url)
    page.goto(f"{live_server.url}/settings/")
    card = page.locator("#settings-api")

    card.get_by_role("button", name="Create token", exact=True).click()
    expect(card.get_by_role("button", name="Delete token")).to_be_visible()
    card.get_by_role("button", name="Copy", exact=True).click()
    expect(card.get_by_role("button", name="Copied")).to_be_visible()
    key = page.evaluate("navigator.clipboard.readText()")
    expect(card.locator("[data-api-token]")).to_have_text(key)
    assert api_accepts(key)

    page.reload()
    expect(card).to_contain_text("You have a token, created on")
    expect(card.locator("[data-api-token]")).to_have_count(0)


def test_a_new_token_replaces_the_old_one_and_delete_removes_it(authenticated_page, live_server, user):
    old = token_for(user).key
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    card = page.locator("#settings-api")
    expect(card).to_contain_text("stops working at once")

    card.get_by_role("button", name="Create new token").click()
    shown = card.locator("[data-api-token]")
    expect(shown).to_be_visible()
    assert api_accepts(shown.inner_text())
    assert not api_accepts(old)

    card.get_by_role("button", name="Delete token").click()
    expect(card.get_by_role("button", name="Create token", exact=True)).to_be_visible()
    assert not ApiToken.objects.filter(user=user).exists()


def test_an_old_sign_in_confirms_the_password_and_then_gets_the_token(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    session = Session.objects.get().get_decoded()
    for record in session["account_authentication_methods"]:
        record["at"] -= 3600
    Session.objects.update(session_data=Session.objects.encode(session))
    card = page.locator("#settings-api")

    card.get_by_role("button", name="Create token", exact=True).click()
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Confirm").click()

    shown = card.locator("[data-api-token]")
    expect(shown).to_be_visible()
    assert api_accepts(shown.inner_text())

    page.goto(f"{live_server.url}/settings/")
    expect(card).to_contain_text("You have a token, created on")


def test_the_api_documentation_forgets_the_token_on_a_reload(page, live_server, user):
    key = token_for(user).key
    page.goto(f"{live_server.url}/api/v1/")
    page.get_by_role("button", name="Authorize", exact=True).click()
    dialog = page.locator(".dialog-ux")
    bearer = dialog.locator(".auth-container", has_text="Bearer")
    bearer.get_by_role("textbox").fill(key)
    bearer.get_by_role("button", name="Apply credentials").click()
    expect(bearer.get_by_role("button", name="Remove authorization")).to_be_visible()
    assert key not in page.evaluate("JSON.stringify(localStorage)")

    page.reload()

    page.get_by_role("button", name="Authorize", exact=True).click()
    expect(bearer.get_by_role("button", name="Apply credentials")).to_be_visible()


def test_a_token_the_api_documentation_stored_earlier_is_removed_on_any_page(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    page.evaluate("""localStorage.setItem("authorized", '{"bearerAuth": {"value": "old-token"}}')""")

    page.goto(f"{live_server.url}/")

    page.wait_for_function("localStorage.getItem('authorized') === null", timeout=5000)
