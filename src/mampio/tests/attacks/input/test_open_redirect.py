"""Open redirects: a link to Mampio whose `next` points to the attacker's site, so that the victim lands on a copy of
the login page after a real sign-in. Every place that redirects to a URL it was given stays on Mampio, for all
spellings of a foreign URL that browsers follow."""

from urllib.parse import urlsplit

import pytest
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

pytestmark = pytest.mark.django_db

# Django itself defuses the spellings "/\\evil.example" and "javascript:" in every redirect.
EVIL_URLS = ["//evil.example/", "https://evil.example/", "https:evil.example"]


def assert_stays_on_site(response) -> None:
    """The response redirects, and to a page of Mampio."""
    assert response.status_code == 302
    location = response["Location"]
    assert urlsplit(location).netloc in ("", "testserver"), location
    assert url_has_allowed_host_and_scheme(location, {"testserver"}), location


@pytest.mark.parametrize("evil", EVIL_URLS)
def test_signing_in_does_not_lead_to_a_foreign_site(client, user, evil):
    response = client.post(
        f"{reverse('account_login')}?next={evil}", {"login": user.email, "password": "test-password", "next": evil}
    )

    assert "_auth_user_id" in client.session
    assert_stays_on_site(response)


@pytest.mark.parametrize("evil", EVIL_URLS)
def test_signing_out_does_not_lead_to_a_foreign_site(client, user, evil):
    client.force_login(user)

    response = client.post(reverse("account_logout"), {"next": evil})

    assert "_auth_user_id" not in client.session
    assert_stays_on_site(response)


@pytest.mark.parametrize("evil", EVIL_URLS)
def test_the_language_switch_does_not_lead_to_a_foreign_site(client, evil):
    response = client.post(reverse("set_language"), {"language": "de", "next": evil}, headers={"Referer": evil})

    assert client.cookies["django_language"].value == "de"
    assert_stays_on_site(response)
