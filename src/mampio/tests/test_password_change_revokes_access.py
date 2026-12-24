"""A new password ends every other access to the account: the personal API and MCP token, the app devices and the
sessions of other browsers and apps."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.test import Client
from django.urls import reverse
from mcp.server.mcpserver.exceptions import ToolError
from rest_framework.authtoken.models import Token

from accounts.models import DeviceToken
from mampio.mcp_server import user_from_authorization
from mampio.tests.language import browser_language
from mampio.tests.test_app_auth import APP, api_get, app_post, sign_in

pytestmark = pytest.mark.django_db

NEW_PASSWORD = "a-new-long-password-7"


class Access:
    """Everything a user is signed in with: both kinds of token, another browser and the app's session."""

    def __init__(self, user):
        self.personal = Token.objects.create(user=user).key
        meta = sign_in(Client(), email=user.email).json()["meta"]
        self.device, self.app_session = meta["access_token"], meta["session_token"]
        self.browser = Client()
        self.browser.force_login(user)

    def working(self) -> set[str]:
        """The names of the ways in that still work."""
        checks = {
            "personal token": api_get(Client(), self.personal).status_code == 200,
            "MCP": self._mcp_accepts(),
            "device token": api_get(Client(), self.device).status_code == 200,
            "app session": Client().get(
                f"{APP}/auth/session", headers={"X-Session-Token": self.app_session}
            ).status_code == 200,
            "browser": self.browser.get(reverse("mampio:settings")).status_code == 200,
        }
        return {name for name, works in checks.items() if works}

    def _mcp_accepts(self) -> bool:
        try:
            user_from_authorization(f"Bearer {self.personal}")
        except ToolError:
            return False
        return True


EVERYTHING = {"personal token", "MCP", "device token", "app session", "browser"}


def reset_password(client: Client, user, mailoutbox) -> None:
    client.post(reverse("account_reset_password"), {"email": user.email})
    link = re.search(r"http://testserver(/accounts/password/reset/key/\S+)", mailoutbox[-1].body).group(1)
    form_url = client.get(link).url
    response = client.post(form_url, {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD})
    assert response.status_code == 302


def test_a_password_reset_ends_every_other_access(client, user, other_user, mailoutbox):
    access, others = Access(user), Access(other_user)
    assert access.working() == EVERYTHING

    reset_password(client, user, mailoutbox)

    assert access.working() == set()
    assert others.working() == EVERYTHING


def test_changing_the_password_ends_every_access_but_the_browser_it_was_changed_in(client, user):
    access = Access(user)
    client.force_login(user)

    response = client.post(
        reverse("account_change_password"),
        {"oldpassword": "test-password", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
    )

    assert response.status_code == 302
    assert access.working() == set()
    assert client.get(reverse("mampio:settings")).status_code == 200


def test_changing_the_password_in_the_app_leaves_only_the_new_session_it_answers_with(user):
    access = Access(user)

    response = app_post(
        Client(), "/account/password/change",
        {"current_password": "test-password", "new_password": NEW_PASSWORD},
        **{"X-Session-Token": access.app_session},
    )

    assert response.status_code == 200, response.content
    assert access.working() == set()
    access.app_session = response.json()["meta"]["session_token"]
    assert access.working() == {"app session"}


def test_a_password_set_by_the_operator_in_the_admin_ends_every_access(admin_client, user):
    access = Access(user)

    response = admin_client.post(
        reverse("admin:auth_user_password_change", args=[user.pk]),
        {"password1": NEW_PASSWORD, "password2": NEW_PASSWORD, "usable_password": "true"},
    )

    assert response.status_code == 302
    assert access.working() == set()


def test_a_refused_password_change_ends_nothing(client, user):
    access = Access(user)
    client.force_login(user)

    client.post(
        reverse("account_change_password"),
        {"oldpassword": "wrong", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
    )

    assert access.working() == EVERYTHING


def test_signing_in_with_an_outdated_password_hash_keeps_the_tokens(client, user):
    """Django stores a stronger hash of the same password then; that is not a new password."""
    personal = Token.objects.create(user=user)
    DeviceToken.issue(user)
    outdated = make_password("test-password", hasher="pbkdf2_sha1")
    get_user_model().objects.filter(pk=user.pk).update(password=outdated)

    client.post(reverse("account_login"), {"login": user.email, "password": "test-password"})

    user.refresh_from_db()
    assert user.password != outdated
    assert Token.objects.get(user=user) == personal
    assert user.device_tokens.count() == 1


@pytest.mark.parametrize(
    ("language", "told"),
    [("en", "Create a new token in the settings"), ("de", "Erstelle in den Einstellungen ein neues Token")],
)
def test_the_user_is_told_that_apps_and_assistants_were_signed_out(client, user, language, told):
    client.force_login(user)

    with browser_language(client, language):
        response = client.post(
            reverse("account_change_password"),
            {"oldpassword": "test-password", "password1": NEW_PASSWORD, "password2": NEW_PASSWORD},
            follow=True,
        )

    assert told in response.content.decode()
