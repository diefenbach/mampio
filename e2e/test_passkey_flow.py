"""Browser tests of passkeys with Chromium's virtual authenticator: add one in the settings, then sign in with it
through the email field's autofill or through the button."""

import re

import pytest
from playwright.sync_api import Page, expect


def add_virtual_authenticator(page: Page):
    """Give the page a platform authenticator that confirms every request with user verification, like Touch ID.

    It also answers the sign-in page's waiting autofill request at once, as if the user picked the passkey.
    """
    session = page.context.new_cdp_session(page)
    session.send("WebAuthn.enable")
    session.send(
        "WebAuthn.addVirtualAuthenticator",
        {
            "options": {
                "protocol": "ctap2",
                "transport": "internal",
                "hasResidentKey": True,
                "hasUserVerification": True,
                "isUserVerified": True,
                "automaticPresenceSimulation": True,
            }
        },
    )
    return session


@pytest.fixture
def virtual_authenticator(page):
    return add_virtual_authenticator(page)


def add_passkey(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/accounts/2fa/webauthn/")
    # Right after signing in, adding a passkey does not ask for the password again.
    page.get_by_role("link", name="Add a passkey", exact=True).click()
    page.get_by_label("Name").fill("Test laptop")
    page.get_by_role("button", name="Create passkey", exact=True).click()
    expect(page.get_by_role("heading", name="Passkeys", exact=True)).to_be_visible()
    expect(page.get_by_text("Test laptop")).to_be_visible()


def log_out(page: Page, base_url: str) -> None:
    page.goto(f"{base_url}/settings/")
    page.get_by_role("button", name="Log out", exact=True).click()


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_the_email_field_offers_the_passkey(authenticated_page, virtual_authenticator, live_server):
    page = authenticated_page
    add_passkey(page, live_server.url)
    sign_ins = []
    page.on("request", lambda request: sign_ins.append(request.method) if "/2fa/webauthn/login/" in request.url else None)

    log_out(page, live_server.url)

    expect(page.get_by_role("heading", name="Shopping lists")).to_be_visible()
    expect(page).to_have_url(re.compile(r"/$"))
    assert sign_ins == ["GET", "POST"]


@pytest.mark.e2e
@pytest.mark.django_db(transaction=True)
def test_the_button_signs_in_with_the_passkey(authenticated_page, virtual_authenticator, live_server):
    page = authenticated_page
    add_passkey(page, live_server.url)
    # A browser without passkey autofill: only the button can start the sign-in.
    page.add_init_script("PublicKeyCredential.isConditionalMediationAvailable = async () => false")

    log_out(page, live_server.url)
    expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    page.get_by_role("button", name="Sign in with a passkey").click()

    expect(page.get_by_role("heading", name="Shopping lists")).to_be_visible()
