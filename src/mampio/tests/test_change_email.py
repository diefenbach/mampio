"""An account has exactly one email address: the settings lead to the page that changes it, a new address replaces the
old one only once it is confirmed, and nothing adds a second one."""

import re

import pytest
from allauth.account.models import EmailAddress
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from mampio.tests.language import browser_language
from mampio.tests.test_app_auth import app_post
from mampio.tests.test_registration import confirmation_link

pytestmark = pytest.mark.django_db

CHANGE_PAGE = reverse("account_email")


@pytest.fixture
def signed_in(client, user, mailoutbox):
    """The user, signed in through the login page, with an empty mailbox."""
    client.post(reverse("account_login"), {"login": user.email, "password": "test-password"})
    mailoutbox.clear()
    return user


def change_email(client, email):
    """Send the page's form for a new address."""
    return client.post(CHANGE_PAGE, {"action_add": "", "email": email})


def addresses(user):
    """The account's addresses, each with whether it is confirmed."""
    return set(EmailAddress.objects.filter(user=user).values_list("email", "verified"))


def test_the_settings_show_the_address_and_lead_to_the_change_page(client, signed_in):
    content = client.get(reverse("mampio:settings")).content.decode()

    section = re.search(r'<section[^>]*id="settings-account".*?</section>', content, re.DOTALL)
    assert section
    assert signed_in.email in section.group(0)
    assert f'href="{CHANGE_PAGE}"' in section.group(0)


@pytest.mark.parametrize(
    ("language", "title", "back"),
    [
        ("en", "Change email address", "Back to settings"),
        ("de", "E-Mail-Adresse ändern", "Zurück zu den Einstellungen"),
    ],
)
def test_the_page_offers_only_to_change_the_address(client, signed_in, language, title, back):
    with browser_language(client, language):
        content = client.get(CHANGE_PAGE).content.decode()

    assert f"<h1 class=\"h3 mb-2\">{title}</h1>" in content
    assert back in content
    assert f'href="{reverse("mampio:settings")}"' in content
    # One field for the new address; no list of addresses to add to, choose from or make primary.
    assert re.findall(r'<input[^>]*name="email"[^>]*>', content) == re.findall(r'<input[^>]*id="new-email"[^>]*>', content)
    assert 'type="radio"' not in content
    assert "action_primary" not in content
    assert "Add Email" not in content


def test_a_new_address_replaces_the_old_one_only_once_confirmed(client, mailoutbox, signed_in):
    change_email(client, "new@example.com")

    signed_in.refresh_from_db()
    assert signed_in.email == "kai@example.com"
    assert ("kai@example.com", True) in addresses(signed_in)

    [message] = mailoutbox
    assert message.to == ["new@example.com"]
    client.post(confirmation_link(message))

    signed_in.refresh_from_db()
    assert signed_in.email == "new@example.com"
    assert addresses(signed_in) == {("new@example.com", True)}
    assert EmailAddress.objects.get(user=signed_in).primary


def test_a_second_address_is_refused(client, signed_in):
    change_email(client, "second@example.com")
    change_email(client, "third@example.com")
    client.post(CHANGE_PAGE, {"action_primary": "", "email": "third@example.com"})

    # Each request only replaces the pending change; the account keeps its one confirmed address.
    assert addresses(signed_in) == {("kai@example.com", True), ("third@example.com", False)}
    signed_in.refresh_from_db()
    assert signed_in.email == "kai@example.com"


def test_the_app_cannot_add_a_second_address_either(user):
    signed_in = app_post(Client(), "/auth/login", {"email": user.email, "password": "test-password"})
    session = {"X-Session-Token": signed_in.json()["meta"]["session_token"]}

    for email in ("second@example.com", "third@example.com"):
        assert app_post(Client(), "/account/email", {"email": email}, **session).status_code == 200

    assert addresses(user) == {("kai@example.com", True), ("third@example.com", False)}


def test_a_pending_change_can_be_cancelled(client, signed_in):
    change_email(client, "new@example.com")
    pending = client.get(CHANGE_PAGE).content.decode()
    assert "new@example.com" in pending
    assert 'name="action_send"' in pending
    assert 'name="action_remove"' in pending

    client.post(CHANGE_PAGE, {"action_remove": "", "email": "new@example.com"})

    assert addresses(signed_in) == {("kai@example.com", True)}
    assert "new@example.com" not in re.sub(r'<div class="alert.*?</div>', "", client.get(CHANGE_PAGE).content.decode(), flags=re.DOTALL)


@pytest.mark.parametrize(
    ("language", "subject", "text"),
    [
        ("en", "Email Changed", "Your email has been changed from kai@example.com to new@example.com."),
        ("de", "E-Mail-Adresse geändert", "Deine E-Mail-Adresse wurde von kai@example.com auf new@example.com geändert."),
    ],
)
def test_the_old_address_is_told_about_the_change(client, mailoutbox, signed_in, language, subject, text):
    with browser_language(client, language):
        change_email(client, "new@example.com")
        [confirmation] = mailoutbox
        mailoutbox.clear()
        client.post(confirmation_link(confirmation))

    [notice] = mailoutbox
    assert notice.to == ["kai@example.com"]
    assert notice.subject == f"[Mampio] {subject}"
    assert text in notice.body
    assert not re.search(r"\b(Sie|Ihr|Ihre|Ihrem)\b", notice.body)


JUST_SENT = {
    "en": "An email was just sent to new@example.com. Please wait a few minutes, then use “Send again”.",
    "de": "An new@example.com ging gerade erst eine E-Mail. Warte bitte ein paar Minuten und klicke dann auf „Nochmal senden“.",
}


@pytest.mark.parametrize("language", ["en", "de"])
def test_sending_again_too_soon_says_so(client, mailoutbox, signed_in, language):
    with browser_language(client, language):
        first = client.post(CHANGE_PAGE, {"action_add": "", "email": "new@example.com"}, follow=True)
        again = client.post(CHANGE_PAGE, {"action_send": "", "email": "new@example.com"}, follow=True)

    assert JUST_SENT[language] not in first.content.decode()
    assert JUST_SENT[language] in again.content.decode()
    assert len(mailoutbox) == 1


def test_asking_for_the_same_change_again_too_soon_says_so(client, mailoutbox, signed_in):
    change_email(client, "new@example.com")
    client.post(CHANGE_PAGE, {"action_remove": "", "email": "new@example.com"})
    mailoutbox.clear()

    page = client.post(CHANGE_PAGE, {"action_add": "", "email": "new@example.com"}, follow=True)

    assert JUST_SENT["en"] in page.content.decode()
    assert not [message for message in mailoutbox if message.to == ["new@example.com"]]


def test_sending_again_after_a_few_minutes_sends_a_new_mail(client, mailoutbox, signed_in):
    change_email(client, "new@example.com")
    mailoutbox.clear()
    cache.clear()  # The limit has run out.

    page = client.post(CHANGE_PAGE, {"action_send": "", "email": "new@example.com"}, follow=True)

    assert JUST_SENT["en"] not in page.content.decode()
    [message] = mailoutbox
    assert message.to == ["new@example.com"]
    client.post(confirmation_link(message))
    assert addresses(signed_in) == {("new@example.com", True)}
