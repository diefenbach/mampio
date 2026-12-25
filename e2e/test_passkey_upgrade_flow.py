"""Browser tests of adding a passkey in one step: with one click on the home page's hint, and quietly right after a
password sign-in, with Chromium's virtual authenticator."""

import re

import pytest
from allauth.mfa.models import Authenticator
from playwright.sync_api import Page, expect

from test_passkey_flow import add_virtual_authenticator


def sign_in_with_password(page: Page, base_url: str, email: str) -> None:
    page.goto(f"{base_url}/accounts/login/")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.get_by_role("heading", name="Shopping lists").wait_for()


@pytest.mark.e2e
@pytest.mark.quiet_passkey_upgrade
@pytest.mark.django_db(transaction=True)
def test_the_hint_adds_a_passkey_with_one_click(page, live_server, user):
    add_virtual_authenticator(page)
    sign_in_with_password(page, live_server.url, user.email)
    hint = page.locator("#passkey-hint")

    with page.expect_response(lambda response: response.request.method == "POST" and "/passkeys/new/" in response.url) as saved:
        hint.get_by_role("link", name="Add a passkey", exact=True).click()

    assert saved.value.status == 201
    expect(page.get_by_text("Passkey added.")).to_be_visible()
    expect(hint).to_have_count(0)
    expect(page).to_have_url(re.compile(r"/$"))
    assert Authenticator.objects.filter(user=user).count() == 1


@pytest.mark.e2e
@pytest.mark.quiet_passkey_upgrade
@pytest.mark.django_db(transaction=True)
def test_a_password_sign_in_asks_the_browser_to_save_a_passkey_quietly(page, live_server, user):
    """Chromium only finishes such an upgrade for a password its own password manager filled in, which a test
    cannot do; this checks Mampio's part: the options are fetched and the browser is asked without a prompt."""
    page.add_init_script(
        """
        window.passkeyRequests = [];
        navigator.credentials.create = async (options) => {
          window.passkeyRequests.push(options.mediation ?? "modal");
          throw new DOMException("The browser declined.", "NotAllowedError");
        };
        """
    )
    with page.expect_response(lambda response: response.request.method == "GET" and "/passkeys/new/" in response.url) as options:
        sign_in_with_password(page, live_server.url, user.email)

    assert options.value.status == 200
    page.wait_for_function("window.passkeyRequests.length > 0")
    assert page.evaluate("window.passkeyRequests") == ["conditional"]
    page.reload()
    page.get_by_role("heading", name="Shopping lists").wait_for()
    assert page.evaluate("window.passkeyRequests") == []
    assert not Authenticator.objects.filter(user=user).exists()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_the_hint_opens_the_add_page_when_the_server_fails(authenticated_page, live_server):
    page = authenticated_page
    page.route("**/passkeys/new/", lambda route: route.fulfill(status=500, body="Server error"))
    page.goto(f"{live_server.url}/")  # Waits for passkeys.js; before that the link simply opens the add page.

    with page.expect_response("**/passkeys/new/"):
        page.locator("#passkey-hint").get_by_role("link", name="Add a passkey", exact=True).click()

    expect(page).to_have_url(f"{live_server.url}/accounts/2fa/webauthn/add/")
    expect(page.get_by_role("button", name="Create passkey", exact=True)).to_be_visible()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_closing_the_browsers_prompt_stays_on_the_home_page(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/")
    page.evaluate(
        """
        () => {
          navigator.credentials.create = async () => {
            setTimeout(() => { window.promptClosed = true; }, 300);
            throw new DOMException("The user closed the prompt.", "NotAllowedError");
          };
        }
        """
    )

    page.locator("#passkey-hint").get_by_role("link", name="Add a passkey", exact=True).click()

    page.wait_for_function("window.promptClosed")
    expect(page).to_have_url(f"{live_server.url}/")


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_the_add_page_says_when_the_browser_cannot_create_the_passkey(authenticated_page, live_server):
    page = authenticated_page
    page.goto(f"{live_server.url}/accounts/2fa/webauthn/add/")
    page.evaluate(
        """
        () => {
          navigator.credentials.create = async () => {
            throw new DOMException("This is an invalid domain.", "SecurityError");
          };
        }
        """
    )

    page.get_by_role("button", name="Create passkey", exact=True).click()

    expect(page.get_by_role("alert")).to_contain_text("The passkey could not be created.")
