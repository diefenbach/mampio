"""The personal token is stored only as a hash and shown once; tokens from before that keep working."""

import io
import re
from datetime import UTC, datetime

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.urls import reverse_lazy
from mcp.server.mcpserver.exceptions import ToolError

from mampio.mcp_server import user_from_authorization
from mampio.tests.conftest import age_sign_in, sign_in_with_password, verified_user
from mampio.tests.test_app_auth import api_get
from mampio.tests.tokens import shown_token

SETTINGS = reverse_lazy("mampio:settings")
HELP = reverse_lazy("mampio:help")
TOKEN_URL = reverse_lazy("mampio:settings-api-token")


def everything_stored() -> str:
    """The whole database as text."""
    output = io.StringIO()
    call_command("dumpdata", stdout=output)
    return output.getvalue()


@pytest.mark.django_db
@pytest.mark.parametrize("headers", [{}, {"HTTP_HX_REQUEST": "true"}], ids=["whole page", "htmx"])
def test_a_new_token_is_shown_once_and_works(client, user, headers):
    sign_in_with_password(client, user)

    created = client.post(TOKEN_URL, {"action": "create"}, **headers)

    assert created.status_code == 200
    key = shown_token(created.content.decode())
    assert key is not None
    assert api_get(Client(), key).status_code == 200
    assert user_from_authorization(f"Bearer {key}") == user
    for page in (SETTINGS, HELP):
        assert key not in client.get(page).content.decode()


@pytest.mark.django_db
def test_the_token_is_not_readable_in_the_database(client, user):
    sign_in_with_password(client, user)

    key = shown_token(client.post(TOKEN_URL, {"action": "create"}).content.decode())

    assert key is not None
    assert key not in everything_stored()


@pytest.mark.django_db
def test_the_token_is_shown_after_confirming_access(client, user):
    sign_in_with_password(client, user)
    age_sign_in(client)
    asked = client.post(TOKEN_URL, {"action": "create"})

    confirmed = client.post(asked.url, {"password": "test-password"})

    key = shown_token(confirmed.content.decode())
    assert key is not None
    assert api_get(Client(), key).status_code == 200


@pytest.mark.django_db
def test_reloading_the_page_after_creating_a_token_leads_back_to_the_settings(client, user):
    sign_in_with_password(client, user)

    response = client.get(TOKEN_URL)

    assert response.status_code == 302
    assert response.url == f"{SETTINGS}#settings-api"


@pytest.mark.django_db(transaction=True)
def test_tokens_from_before_the_change_keep_working_and_lose_their_plain_text():
    before, after = [("accounts", "0006_api_token")], [("accounts", "0007_hash_api_tokens")]
    executor = MigrationExecutor(connection)
    executor.migrate(before)
    old_apps = executor.loader.project_state([*before, ("authtoken", "0004_alter_tokenproxy_options")]).apps
    OldToken = old_apps.get_model("authtoken", "Token")
    made = datetime(2026, 12, 17, 9, 30, tzinfo=UTC)
    keys = {}
    for email in ("cook@example.com", "baker@example.com"):
        user = verified_user(email)
        keys[user] = f"{user.pk:040x}"
        OldToken.objects.create(key=keys[user], user_id=user.pk)
    OldToken.objects.update(created=made)

    executor = MigrationExecutor(connection)
    executor.migrate(after)
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())  # whatever comes after, for this and the next tests

    for user, key in keys.items():
        assert api_get(Client(), key).status_code == 200
        assert user_from_authorization(f"Bearer {key}") == user
        assert user.api_token.created_at == made
    assert all(key not in everything_stored() for key in keys.values())


@pytest.mark.django_db
def test_the_stored_hash_itself_is_no_token(client, user):
    """Whoever reads the database must not be able to sign in with what is in it."""
    sign_in_with_password(client, user)
    client.post(TOKEN_URL, {"action": "create"})

    stored = re.findall(r'"key_hash": "([0-9a-f]{64})"', everything_stored())

    assert len(stored) == 1
    assert api_get(Client(), stored[0]).status_code == 401
    with pytest.raises(ToolError):
        user_from_authorization(f"Bearer {stored[0]}")
