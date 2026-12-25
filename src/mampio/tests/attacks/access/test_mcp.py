"""An attacker with an own token calls the MCP tools, over HTTP as an assistant does, with the IDs and titles of
another user's records. The tool refuses with Mampio's own error (a crash does not count), shows nothing of the
victim, and no row of the database changes.

The tools are read from the server: a new ID argument fails until it is in TOOL_ATTACKS.
"""

import base64
from collections.abc import Callable, Iterator

import pytest

from mampio.mcp_server import mcp
from mampio.tests.attacks.access.requests import HACKED_LIST, HACKED_RECIPE
from mampio.tests.attacks.helpers import PLANNED_DAY, Records, database_snapshot, tool_error
from mampio.tests.gemini import png
from mampio.tests.mcp_client import mcp_http

pytestmark = pytest.mark.django_db(transaction=True)

DAY = PLANNED_DAY.isoformat()
PICTURE = base64.b64encode(png((4, 4))).decode()
NAME = {"name": "hacked"}
Arguments = Callable[[Records, Records], dict]

# By tool and ID argument: the arguments with the ID of `target`'s record there, and `own` records in every other one.
TOOL_ATTACKS: dict[tuple[str, str], Arguments] = {
    ("get_recipe", "recipe_id"): lambda target, own: {"recipe_id": target.recipe.pk},
    ("update_recipe", "recipe_id"): lambda target, own: {"recipe_id": target.recipe.pk, "changes": HACKED_RECIPE},
    ("set_recipe_favorite", "recipe_id"): lambda target, own: {"recipe_id": target.recipe.pk, "is_favorite": True},
    ("set_recipe_image", "recipe_id"): lambda target, own: {"recipe_id": target.recipe.pk, "image_base64": PICTURE},
    ("generate_recipe_image", "recipe_id"): lambda target, own: {"recipe_id": target.recipe.pk},
    ("clear_recipe_image", "recipe_id"): lambda target, own: {"recipe_id": target.recipe.pk},
    ("delete_recipe", "recipe_id"): lambda target, own: {"recipe_id": target.recipe.pk},
    ("reorder_recipes", "recipe_ids"): lambda target, own: {"recipe_ids": [target.recipe.pk]},
    ("reorder_recipe_ingredients", "recipe_id"): lambda target, own: {
        "recipe_id": target.recipe.pk, "line_ids": [own.recipe.ingredients.get().pk]},
    ("reorder_recipe_ingredients", "line_ids"): lambda target, own: {
        "recipe_id": own.recipe.pk, "line_ids": [target.recipe.ingredients.get().pk]},
    ("reorder_recipe_steps", "recipe_id"): lambda target, own: {
        "recipe_id": target.recipe.pk, "line_ids": [own.recipe.steps.get().pk]},
    ("reorder_recipe_steps", "line_ids"): lambda target, own: {
        "recipe_id": own.recipe.pk, "line_ids": [target.recipe.steps.get().pk]},
    ("add_recipe_to_list", "recipe_id"): lambda target, own: {
        "recipe_id": target.recipe.pk, "list_id": own.shopping_list.pk},
    ("add_recipe_to_list", "list_id"): lambda target, own: {
        "recipe_id": own.recipe.pk, "list_id": target.shopping_list.pk},
    ("set_meal_plan_recipe", "recipe_id"): lambda target, own: {
        "date": DAY, "meal": "lunch", "recipe_id": target.recipe.pk},
    ("add_meal_plan_week_to_list", "list_id"): lambda target, own: {"week": DAY, "list_id": target.shopping_list.pk},
    ("get_shopping_list", "list_id"): lambda target, own: {"list_id": target.shopping_list.pk},
    ("update_shopping_list", "list_id"): lambda target, own: {
        "list_id": target.shopping_list.pk, "changes": HACKED_LIST},
    ("delete_shopping_list", "list_id"): lambda target, own: {"list_id": target.shopping_list.pk},
    ("delete_completed_items", "list_id"): lambda target, own: {"list_id": target.shopping_list.pk},
    ("reorder_shopping_lists", "list_ids"): lambda target, own: {"list_ids": [target.shopping_list.pk]},
    ("reorder_shopping_items", "list_id"): lambda target, own: {
        "list_id": target.shopping_list.pk, "item_ids": [own.completed_item.pk, own.item.pk]},
    ("reorder_shopping_items", "item_ids"): lambda target, own: {
        "list_id": own.shopping_list.pk, "item_ids": [target.completed_item.pk, target.item.pk]},
    ("add_item_to_list", "list_id"): lambda target, own: {"list_id": target.shopping_list.pk, **NAME},
    ("list_shopping_items", "list_id"): lambda target, own: {"list_id": target.shopping_list.pk},
    ("set_item_checked", "list_id"): lambda target, own: {
        "list_id": target.shopping_list.pk, "item_id": own.item.pk},
    ("set_item_checked", "item_id"): lambda target, own: {"list_id": own.shopping_list.pk, "item_id": target.item.pk},
    ("get_shopping_item", "item_id"): lambda target, own: {"item_id": target.item.pk},
    ("update_shopping_item", "item_id"): lambda target, own: {"item_id": target.item.pk, "changes": NAME},
    ("delete_shopping_item", "item_id"): lambda target, own: {"item_id": target.item.pk},
    ("get_article", "article_id"): lambda target, own: {"article_id": target.article.pk},
    ("update_article", "article_id"): lambda target, own: {"article_id": target.article.pk, "changes": NAME},
    ("get_department", "department_id"): lambda target, own: {"department_id": target.department.pk},
    ("update_department", "department_id"): lambda target, own: {
        "department_id": target.department.pk, "changes": NAME},
}
# Tools that find a recipe by its title too.
TITLE_ATTACKS = {
    "update_recipe": {"changes": HACKED_RECIPE},
    "set_recipe_favorite": {"is_favorite": True},
    "add_recipe_to_list": {},
    "set_meal_plan_recipe": {"date": DAY},
}
READS = {"get_recipe", "get_shopping_list", "get_shopping_item", "get_article", "get_department", "list_shopping_items"}

Call = Callable[[Records, str, dict], dict]


@pytest.fixture
def call() -> Iterator[Call]:
    """Call a tool with a person's token and return the result."""
    with mcp_http() as send:
        yield lambda person, tool, arguments: send(
            "tools/call", {"name": tool, "arguments": arguments}, authorization=f"Bearer {person.token.key}"
        )


def assert_no_leak(result: dict, victim: Records) -> None:
    """The result names neither the victim's records nor their email address."""
    text = str(result).lower()
    assert victim.word.lower() not in text
    assert victim.user.email not in text


def test_every_argument_that_names_a_record_is_attacked():
    arguments = {(tool.name, name) for tool in mcp._tool_manager.list_tools() for name in tool.parameters["properties"]}

    assert {pair for pair in arguments if pair[1].endswith(("_id", "_ids"))} == set(TOOL_ATTACKS)
    assert {tool for tool, name in arguments if name == "recipe_title"} == set(TITLE_ATTACKS)


@pytest.mark.parametrize("tool, argument", list(TOOL_ATTACKS))
def test_the_id_of_another_users_record_is_refused(call, attacker, victim, gemini, tool, argument):
    before = database_snapshot()

    result = call(attacker, tool, TOOL_ATTACKS[tool, argument](victim, attacker))

    # A list of IDs that is not exactly the own records is invalid as a whole.
    assert tool_error(result)["code"] == ("invalid_input" if argument.endswith("_ids") else "not_found")
    assert_no_leak(result, victim)
    assert database_snapshot() == before
    assert gemini.requests == []


@pytest.mark.parametrize("tool, argument", list(TOOL_ATTACKS))
def test_the_same_call_works_for_the_owner(call, victim, gemini, tool, argument):
    """Control: the refusal above is about the owner, not about arguments that are wrong anyway."""
    before = database_snapshot()

    result = call(victim, tool, TOOL_ATTACKS[tool, argument](victim, victim))

    assert not result.get("isError"), result
    if tool not in READS:
        assert database_snapshot() != before


@pytest.mark.parametrize("tool", list(TITLE_ATTACKS))
def test_the_title_of_another_users_recipe_is_not_found(call, attacker, victim, tool):
    before = database_snapshot()

    result = call(attacker, tool, {"recipe_title": victim.recipe.title, **TITLE_ATTACKS[tool]})

    assert tool_error(result)["code"] == "not_found"
    assert_no_leak(result, victim)
    assert database_snapshot() == before


@pytest.mark.parametrize("tool", ["list_articles", "list_departments", "list_recipes", "list_shopping_items",
                                  "list_shopping_lists", "get_meal_plan_week"])
def test_collections_hold_only_own_records(call, attacker, victim, tool):
    result = call(attacker, tool, {"week": DAY} if tool == "get_meal_plan_week" else {})

    assert attacker.word in str(result)
    assert_no_leak(result, victim)


def test_clearing_a_day_keeps_another_users_plan(call, attacker, victim):
    call(attacker, "clear_meal_plan_day", {"date": DAY})

    assert not attacker.user.meal_plan_entries.exists()
    assert victim.user.meal_plan_entries.get() == victim.meal
