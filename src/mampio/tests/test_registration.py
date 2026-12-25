"""Sign-up and sign-in by email with confirmation, password reset, and Google and Apple sign-in."""

import re
from urllib.parse import parse_qs, urlparse

import pytest
from allauth.account.models import EmailAddress
from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client, override_settings
from django.urls import reverse
from mampio.models import Department
from mampio.tests.language import browser_language

GOOGLE_PROVIDERS = {
    "google": {
        "APPS": [{"client_id": "google-client-id", "secret": "google-secret", "key": ""}],
        "SCOPE": ["profile", "email"],
    }
}

APPLE_PROVIDERS = {
    "apple": {
        "APPS": [
            {
                "client_id": "com.mampio.app.web",
                "secret": "KEYID12345",
                "key": "TEAMID1234",
                "settings": {"certificate_key": "not-used-because-the-token-endpoint-is-mocked"},
            }
        ],
        "SCOPE": ["name", "email"],
    }
}
APPLE_ENVIRONMENT = {
    "APPLE_CLIENT_ID": "com.mampio.app.web",
    "APPLE_KEY_ID": "KEYID12345",
    "APPLE_TEAM_ID": "TEAMID1234",
    "APPLE_PRIVATE_KEY": "-----BEGIN PRIVATE KEY-----\\nline-one\\nline-two\\n-----END PRIVATE KEY-----",
}


def signup(client, email="new@example.com", password="Sup3r-secret-pass", **fields):
    return client.post(
        reverse("account_signup"),
        {"email": email, "password1": password, "password2": password, "at_least_18": "on"} | fields,
    )


def confirmation_link(message):
    return re.search(r"https?://[^/\s]+(/accounts/confirm-email/\S+/)", message.body).group(1)


@pytest.mark.django_db
def test_signup_sends_a_confirmation_email_and_does_not_sign_in(client, mailoutbox):
    response = signup(client)

    assert response.status_code == 302
    assert response.url == reverse("account_email_verification_sent")
    user = get_user_model().objects.get(email="new@example.com")
    assert not EmailAddress.objects.get(user=user).verified
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ["new@example.com"]
    assert client.get(reverse("mampio:home")).status_code == 302


AGE_CONFIRMATION = {
    "en": ("I confirm that I am at least 18 years old.", "This field is required."),
    "de": ("Ich bestätige, dass ich mindestens 18 Jahre alt bin.", "Dieses Feld ist zwingend erforderlich."),
}


@pytest.mark.django_db
@pytest.mark.parametrize("language", ["en", "de"])
def test_signup_without_confirming_the_age_creates_no_account(client, mailoutbox, language):
    label, error = AGE_CONFIRMATION[language]

    with browser_language(client, language):
        response = signup(client, at_least_18="")

    content = response.content.decode()
    assert label in content
    assert error in content
    assert not get_user_model().objects.exists()
    assert mailoutbox == []


@pytest.mark.django_db
def test_signup_seeds_the_default_departments(client):
    signup(client)

    user = get_user_model().objects.get(email="new@example.com")
    assert Department.objects.filter(user=user).exists()


@pytest.mark.django_db
def test_signup_with_a_taken_email_keeps_one_account_and_does_not_reveal_it(
    client, user, mailoutbox
):
    response = signup(client, email=user.email)

    assert response.status_code == 302
    assert response.url == reverse("account_email_verification_sent")
    assert get_user_model().objects.filter(email__iexact=user.email).count() == 1
    assert mailoutbox[0].to == [user.email]


@pytest.mark.django_db
def test_unverified_user_cannot_sign_in(client, mailoutbox):
    signup(client)
    client.logout()

    response = client.post(
        reverse("account_login"), {"login": "new@example.com", "password": "Sup3r-secret-pass"}
    )

    assert response.status_code == 302
    assert response.url == reverse("account_email_verification_sent")
    assert client.get(reverse("mampio:home")).status_code == 302


@pytest.mark.django_db
def test_confirmation_link_verifies_the_address_and_signs_in(client, mailoutbox):
    signup(client)
    link = confirmation_link(mailoutbox[0])

    response = client.post(link)

    assert response.status_code == 302
    assert response.url == reverse("mampio:home")
    assert EmailAddress.objects.get(email="new@example.com").verified
    assert client.get(reverse("mampio:home")).status_code == 200


@pytest.mark.django_db
def test_login_page_links_to_signup_and_password_reset(client):
    content = client.get(reverse("account_login")).content.decode()

    assert reverse("account_signup") in content
    assert reverse("account_reset_password") in content


@pytest.mark.django_db
def test_password_reset_sends_an_email(client, user, mailoutbox):
    response = client.post(reverse("account_reset_password"), {"email": user.email})

    assert response.status_code == 302
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == [user.email]


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS={})
def test_social_buttons_are_hidden_without_credentials(client):
    content = client.get(reverse("account_login")).content.decode()

    assert "Google" not in content
    assert "Apple" not in content


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS)
def test_google_button_is_shown_when_configured(client):
    content = client.get(reverse("account_login")).content.decode()

    assert "Google" in content
    assert reverse("google_login") in content


def confirm_age(client, email):
    """Finish a first Google or Apple sign-in on the page that asks for the age."""
    return client.post(reverse("socialaccount_signup"), {"email": email, "at_least_18": "on"})


def complete_google_login(client, mocker, claims, process="login"):
    response = client.post(reverse("google_login"), {"process": process})
    assert response.status_code == 302
    state = parse_qs(urlparse(response.url).query)["state"][0]
    mocker.patch(
        "allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
        return_value={"access_token": "access-token", "id_token": "id-token"},
    )
    mocker.patch("allauth.socialaccount.providers.google.views._verify_and_decode", return_value=claims)
    return client.get(reverse("google_callback"), {"code": "code", "state": state})


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS)
def test_google_login_creates_a_verified_account_and_asks_for_the_age_only_once(client, mocker):
    claims = {"sub": "google-1", "email": "cook@gmail.com", "email_verified": True}
    complete_google_login(client, mocker, claims)
    response = confirm_age(client, "cook@gmail.com")

    assert response.status_code == 302
    assert response.url == reverse("mampio:home")
    user = get_user_model().objects.get(email="cook@gmail.com")
    assert EmailAddress.objects.get(user=user).verified
    assert SocialAccount.objects.filter(user=user, provider="google", uid="google-1").exists()
    assert Department.objects.filter(user=user).exists()

    client.logout()
    assert complete_google_login(client, mocker, claims).url == reverse("mampio:home")
    assert client.get(reverse("mampio:home")).status_code == 200


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS)
@pytest.mark.parametrize("language", ["en", "de"])
def test_first_google_login_without_confirming_the_age_creates_no_account(client, mocker, language):
    label, error = AGE_CONFIRMATION[language]

    with browser_language(client, language):
        response = complete_google_login(
            client, mocker, {"sub": "google-1", "email": "cook@gmail.com", "email_verified": True}
        )
        assert not get_user_model().objects.exists()
        page = client.get(response.url).content.decode()
        refused = client.post(reverse("socialaccount_signup"), {"email": "cook@gmail.com"}).content.decode()

    assert label in page
    assert "cook@gmail.com" in page
    assert error not in page
    assert error in refused
    assert not get_user_model().objects.exists()
    assert client.get(reverse("mampio:home")).status_code == 302


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=GOOGLE_PROVIDERS)
def test_google_login_connects_an_existing_account_with_the_same_email(client, mocker, user):
    response = complete_google_login(
        client, mocker, {"sub": "google-2", "email": user.email, "email_verified": True}
    )

    assert response.status_code == 302
    assert response.url == reverse("mampio:home")
    assert get_user_model().objects.filter(email__iexact=user.email).count() == 1
    assert SocialAccount.objects.filter(user=user, provider="google").exists()


def test_google_provider_is_configured_from_environment(monkeypatch):
    from project.settings.base import google_provider_from_environment

    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    assert google_provider_from_environment() == {}

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret")
    provider = google_provider_from_environment()["google"]
    assert provider["APPS"] == [{"client_id": "client-id", "secret": "client-secret", "key": ""}]


@pytest.mark.django_db
@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=APPLE_PROVIDERS)
def test_apple_button_is_shown_on_login_and_signup_when_configured(client):
    for page in ("account_login", "account_signup"):
        content = client.get(reverse(page)).content.decode()

        assert "Continue with Apple" in content
        assert reverse("apple_login") in content
        assert "bi-apple" in content
        assert "Google" not in content


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=APPLE_PROVIDERS, LANGUAGE_CODE="de")
def test_apple_button_uses_apples_german_wording(client):
    content = client.get(reverse("account_login"), headers={"accept-language": "de"}).content.decode()

    assert "Mit Apple fortfahren" in content


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=APPLE_PROVIDERS)
def test_apple_login_asks_for_the_email_address_and_a_form_post_answer(client):
    response = client.post(reverse("apple_login"))

    assert response.status_code == 302
    query = parse_qs(urlparse(response.url).query)
    assert response.url.startswith("https://appleid.apple.com/auth/authorize")
    assert query["client_id"] == ["com.mampio.app.web"]
    assert query["response_mode"] == ["form_post"]
    assert "email" in query["scope"][0].split()


def complete_apple_login(client, mocker, claims):
    """Run the Apple flow as a browser does: Apple's answer is a cross-site POST without our cookies."""
    response = client.post(reverse("apple_login"))
    assert response.status_code == 302
    state = parse_qs(urlparse(response.url).query)["state"][0]

    apple_form_post = Client(enforce_csrf_checks=True)
    response = apple_form_post.post(reverse("apple_callback"), {"code": "code", "state": state})
    assert response.status_code == 302
    client.cookies["apple-login-session"] = apple_form_post.cookies["apple-login-session"].value

    mocker.patch(
        "allauth.socialaccount.providers.apple.client.AppleOAuth2Client.get_access_token",
        return_value={"access_token": "access-token", "id_token": "id-token"},
    )
    mocker.patch(
        "allauth.socialaccount.providers.apple.views.AppleOAuth2Adapter.get_verified_identity_data",
        return_value=claims,
    )
    return client.get(response.url)


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=APPLE_PROVIDERS)
def test_apple_callback_accepts_only_post(client):
    assert client.get(reverse("apple_callback")).status_code == 405


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=APPLE_PROVIDERS)
def test_apple_login_with_a_hidden_email_creates_a_new_verified_account(client, mocker, user):
    relay = "x7k2p9@privaterelay.appleid.com"
    complete_apple_login(client, mocker, {"sub": "apple-1", "email": relay, "email_verified": "true"})
    assert not get_user_model().objects.filter(email=relay).exists()
    response = confirm_age(client, relay)

    assert response.status_code == 302
    assert response.url == reverse("mampio:home")
    apple_user = get_user_model().objects.get(email=relay)
    assert apple_user != user
    assert EmailAddress.objects.get(user=apple_user).verified
    assert SocialAccount.objects.filter(user=apple_user, provider="apple", uid="apple-1").exists()
    assert Department.objects.filter(user=apple_user).exists()
    assert client.get(reverse("mampio:home")).status_code == 200


@pytest.mark.django_db
@override_settings(SOCIALACCOUNT_PROVIDERS=APPLE_PROVIDERS)
def test_apple_login_connects_an_existing_account_with_the_same_email(client, mocker, user):
    response = complete_apple_login(
        client, mocker, {"sub": "apple-2", "email": user.email, "email_verified": "true"}
    )

    assert response.status_code == 302
    assert response.url == reverse("mampio:home")
    assert get_user_model().objects.filter(email__iexact=user.email).count() == 1
    assert SocialAccount.objects.filter(user=user, provider="apple").exists()


@pytest.mark.parametrize("missing", sorted(APPLE_ENVIRONMENT))
def test_apple_provider_needs_all_four_environment_variables(monkeypatch, missing):
    from project.settings.base import apple_provider_from_environment

    for name, value in APPLE_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv(missing, " ")

    assert apple_provider_from_environment() == {}


def test_apple_provider_is_configured_from_environment(monkeypatch):
    from project.settings.base import apple_provider_from_environment

    for name, value in APPLE_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)

    provider = apple_provider_from_environment()["apple"]
    assert provider["APPS"] == [
        {
            "client_id": "com.mampio.app.web",
            "secret": "KEYID12345",
            "key": "TEAMID1234",
            "settings": {
                "certificate_key": (
                    "-----BEGIN PRIVATE KEY-----\nline-one\nline-two\n-----END PRIVATE KEY-----"
                )
            },
        }
    ]
    assert "email" in provider["SCOPE"]


def test_apple_private_key_keeps_real_line_breaks(monkeypatch):
    from project.settings.base import apple_provider_from_environment

    for name, value in APPLE_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("APPLE_PRIVATE_KEY", "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n")

    key = apple_provider_from_environment()["apple"]["APPS"][0]["settings"]["certificate_key"]
    assert key == "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"


def test_signing_in_shows_no_success_message(client, user):
    response = client.post(reverse("account_login"), {"login": user.email, "password": "test-password"}, follow=True)

    assert response.context["user"].is_authenticated
    assert [str(message) for message in get_messages(response.wsgi_request)] == []
