"""Without a sign-in nothing of the app answers: the web UI sends to the login, the REST API and the MCP server
refuse, with no token as with a wrong one. Nothing leaks and nothing changes.

The URLs and tools are read from the project, so a new one is attacked without changing this file. A URL that should
be public needs an entry here with a reason.
"""

import pytest
from django.test import Client
from django.urls import resolve, reverse

from mampio.mcp_server import mcp
from mampio.tests.attacks.access.requests import API_ATTACKS, WEB_ATTACKS
from mampio.tests.attacks.access.test_mcp import TOOL_ATTACKS
from mampio.tests.attacks.helpers import PLANNED_DAY, assert_no_leak, database_snapshot, routes
from mampio.tests.mcp_client import mcp_http

PUBLIC = {
    "recipe-public": "a recipe its owner shares; access/test_share_links.py",
    "apple-app-site-association": "names the iPhone app; Apple reads it without a sign-in",
    "set_language": "keeps the language in a cookie",
    "swagger-ui": "the API's documentation, without records",
    "api-schema": "the API's description, without records",
    "api-schema-chatgpt": "the API's description, without records",
}
# allauth's own pages: signing in, signing up and the app's sign-in. They decide themselves what needs a sign-in.
ALLAUTH = ("accounts/", "_allauth/")

PRIVATE = [(route, method) for route in routes() if route.name not in PUBLIC and not route.path.startswith(ALLAUTH)
           for method in route.methods]
WEB = [(route.name, method) for route, method in PRIVATE if not route.path.startswith("api/")]
API = [(route.name, method) for route, method in PRIVATE if route.path.startswith("api/")]
DAY = {"mampio:planner-clear": {"day": PLANNED_DAY.isoformat()}, "meal-plan-detail": {"date": PLANNED_DAY.isoformat()}}

WRONG_CREDENTIALS = {
    "none": None,
    "unknown token": "Bearer 0123456789abcdef0123456789abcdef01234567",
    "unknown device token": "Bearer mpa_0123456789abcdef0123456789abcdef",
}


def send(client: Client, name: str, method: str, attacks: dict, victim, **headers: str):
    """Send the attack on the victim's record, or an empty request to a URL without an ID."""
    if attack := attacks.get((name, method)):
        return attack.send(client, name, method, victim, **headers)
    return getattr(client, method)(reverse(name, kwargs=DAY.get(name)), headers=headers)


@pytest.mark.django_db
@pytest.mark.parametrize("name, method", WEB)
def test_the_web_ui_sends_strangers_to_the_login(client, victim, name, method):
    before = database_snapshot()

    response = send(client, name, method, WEB_ATTACKS, victim)

    assert response.status_code == 302
    assert resolve(response["Location"].partition("?")[0]).view_name == "account_login"
    assert_no_leak(response, victim)
    assert database_snapshot() == before


@pytest.mark.django_db
@pytest.mark.parametrize("credentials", list(WRONG_CREDENTIALS))
@pytest.mark.parametrize("name, method", API)
def test_the_api_refuses_strangers(client, victim, name, method, credentials):
    header = WRONG_CREDENTIALS[credentials]
    before = database_snapshot()

    response = send(client, name, method, API_ATTACKS, victim, **({"Authorization": header} if header else {}))

    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"
    assert_no_leak(response, victim)
    assert database_snapshot() == before


# The smallest valid arguments of the tools that name no record.
ARGUMENTS = {
    "create_shopping_list": {"title": "hacked", "date": "2027-01-06"}, "create_recipe": {"title": "hacked"},
    "resolve_department": {"name": "dairy"}, "import_recipes": {"recipes": [{"title": "hacked"}]},
    "import_shopping_lists": {"lists": [{"title": "hacked"}]}, "clear_meal_plan_day": {"date": "2027-01-06"},
}


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("credentials", list(WRONG_CREDENTIALS))
def test_no_mcp_tool_answers_strangers(victim, gemini, credentials):
    arguments = {tool: attack(victim, victim) for (tool, _argument), attack in TOOL_ATTACKS.items()} | ARGUMENTS
    before = database_snapshot()

    with mcp_http() as rpc:
        for tool in mcp._tool_manager.list_tools():
            result = rpc("tools/call", {"name": tool.name, "arguments": arguments.get(tool.name, {})},
                         authorization=WRONG_CREDENTIALS[credentials])

            assert result["isError"] is True, tool.name
            assert "Mampio token" in result["content"][0]["text"], tool.name
            assert victim.word not in str(result), tool.name
    assert database_snapshot() == before
