"""Browser tests of adding a passkey: quietly right after a password sign-in, and what the add page says when the
browser cannot create one."""

import pytest
from allauth.mfa.models import Authenticator
from playwright.sync_api import Page, expect


def sign_in_with_password(page: Page, base_url: str, email: str) -> None:
    page.goto(f"{base_url}/accounts/login/")
    page.get_by_label("Email").fill(email)
    page.get_by_label("Password").fill("test-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.get_by_role("heading", name="Shopping lists").wait_for()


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
