"""Browser test of the home page's passkey hint: it links to adding a passkey and goes away for good."""

import re

import pytest
from playwright.sync_api import expect


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_passkey_hint_is_dismissed_for_good(authenticated_page, user, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/")
    hint = page.get_by_role("status").filter(has_text="Sign in faster with Face ID?")
    expect(hint.get_by_role("link", name="Add a passkey", exact=True)).to_have_attribute(
        "href", "/accounts/2fa/webauthn/add/"
    )

    hint.get_by_role("button", name="Dismiss", exact=True).click()

    expect(hint).to_have_count(0)
    expect(page).to_have_url(re.compile(r"/$"))
    user.refresh_from_db()
    assert user.passkey_hint_dismissed is True
    page.reload()
    expect(page.get_by_text("Sign in faster with Face ID?")).to_have_count(0)
