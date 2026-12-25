"""Browser tests of Mampio in a browser without WebAuthn: no script errors, and passkey actions explain themselves."""

import pytest
from playwright.sync_api import Page, expect

from test_passkey_flow import add_passkey, add_virtual_authenticator

EXPLANATION = "This browser does not support passkeys."


@pytest.fixture
def script_errors(page: Page) -> list[str]:
    """Remove the WebAuthn API from every page and collect the errors no script caught."""
    page.add_init_script("delete window.PublicKeyCredential")
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(error.message))
    return errors


@pytest.mark.e2e
@pytest.mark.quiet_passkey_upgrade
@pytest.mark.django_db(transaction=True)
def test_the_home_page_after_a_password_sign_in_offers_no_passkey(page, script_errors, live_server, user):
    page.goto(f"{live_server.url}/accounts/login/")
    page.get_by_label("Email").fill(user.email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in", exact=True).click()

    expect(page.get_by_role("heading", name="Shopping lists")).to_be_visible()
    page.wait_for_load_state("networkidle")
    assert script_errors == []
    expect(page.locator("#passkey-hint")).to_be_hidden()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_the_sign_in_page_disables_the_passkey_button(page, script_errors, live_server):
    page.goto(f"{live_server.url}/accounts/login/")

    expect(page.get_by_text(EXPLANATION)).to_be_visible()
    expect(page.get_by_role("button", name="Sign in with a passkey")).to_be_disabled()
    assert script_errors == []


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_confirming_access_with_a_passkey_from_another_device_is_disabled(authenticated_page, live_server):
    page = authenticated_page
    add_virtual_authenticator(page)
    add_passkey(page, live_server.url)
    page.add_init_script("delete window.PublicKeyCredential")

    page.goto(f"{live_server.url}/accounts/2fa/webauthn/reauthenticate/")

    expect(page.get_by_text(EXPLANATION)).to_be_visible()
    expect(page.get_by_role("button", name="Use a security key")).to_be_disabled()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("path", ["/settings/", "/accounts/2fa/webauthn/"])
def test_pages_explain_why_no_passkey_can_be_added(script_errors, authenticated_page, live_server, path):
    page = authenticated_page

    page.goto(f"{live_server.url}{path}")

    expect(page.get_by_text(EXPLANATION)).to_be_visible()
    expect(page.get_by_role("link", name="Add a passkey", exact=True)).to_be_hidden()
    assert script_errors == []


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_the_add_page_disables_creating_a_passkey(script_errors, authenticated_page, live_server):
    page = authenticated_page

    page.goto(f"{live_server.url}/accounts/2fa/webauthn/add/")

    expect(page.get_by_text(EXPLANATION)).to_be_visible()
    expect(page.get_by_role("button", name="Create passkey", exact=True)).to_be_disabled()
    assert script_errors == []
