"""Browser test of changing the account's one email address from the settings."""

import re

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]


def test_the_email_address_changes_after_confirming_the_new_one(authenticated_page, live_server, user, mailoutbox):
    page = authenticated_page
    page.goto(f"{live_server.url}/settings/")
    account = page.locator("#settings-account")
    expect(account).to_contain_text(user.email)
    account.get_by_role("link", name="Change email address").click()

    page.get_by_label("New email address").fill("new-kai@example.com")
    page.get_by_role("button", name="Send confirmation email").click()
    expect(page.locator("[data-pending-email]")).to_contain_text("new-kai@example.com")
    expect(page.locator("[data-current-email]")).to_have_text(user.email)

    [message] = mailoutbox
    assert message.to == ["new-kai@example.com"]
    page.goto(re.search(r"https?://\S+/accounts/confirm-email/\S+/", message.body).group(0))
    page.get_by_role("button", name="Confirm").click()

    page.goto(f"{live_server.url}/accounts/email/")
    expect(page.locator("[data-current-email]")).to_have_text("new-kai@example.com")
    expect(page.locator("[data-pending-email]")).to_have_count(0)
    page.get_by_role("link", name="Back to settings").click()
    expect(page.locator("#settings-account")).to_contain_text("new-kai@example.com")
