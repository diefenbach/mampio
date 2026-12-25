"""MCP server: the Mampio tools for AI assistants, authenticated with the user's Bearer token.

Each tool calls the same services as the web UI and the REST API; run it with `python -m
mampio.mcp_server`.
"""

from __future__ import annotations

import base64
import binascii
import logging
import os
import json
from math import ceil
from datetime import date as Date
from functools import wraps
from pathlib import Path
from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, Any

import anyio.to_thread
import django
from django.conf import settings
from django.db import close_old_connections, connections

if TYPE_CHECKING:
    from accounts.models import User

if not settings.configured:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "project.settings.production")
    django.setup()

from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver import Context, Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictBool, StrictInt, create_model
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework.request import Request
from rest_framework.views import APIView
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from accounts.models import ApiToken
from mampio.models import MealPlanEntry, Recipe, ShoppingList
from mampio.errors import ServiceError
from mampio.image_download import MAX_BYTES as MAX_IMAGE_BYTES, ImageDownloadError, reencode_image
from mampio.validation import (
    NAME_LIMIT, QUANTITY_LIMIT, DESCRIPTION_LIMIT, STEP_LIMIT, IMAGE_URL_LIMIT,
    COUNT_LIMIT, DEFAULT_LIST_LIMIT, MAX_LIST_LIMIT, SERVINGS_LIMIT, check_import_size, clean_count,
)
from mampio.workload import count_user_work
from mampio.presenters import (
    recipe_data as _recipe_payload, shopping_list_data as _shopping_list_payload,
    item_data as _item_payload, article_data as _article_payload,
)
from mampio.services import (
    department_data,
    list_department_data,
    resolve_department as resolve_owned_department,
    add_item_to_owned_list,
    add_meal_plan_to_owned_list,
    add_recipe_to_owned_list,
    clear_meal_plan_day as clear_planned_day,
    meal_plan_slot_data,
    meal_plan_week_data,
    plan_owned_recipe,
    update_owned_recipe,
    update_owned_shopping_item,
    update_owned_shopping_list,
    update_owned_article,
    update_owned_department,
    set_owned_recipe_favorite,
    set_owned_recipe_image,
    clear_owned_recipe_image,
    check_image_size,
    delete_owned_shopping_item,
    delete_completed_items_from_owned_list,
    get_owned_recipe,
    get_owned_shopping_list,
    get_owned_shopping_item,
    get_owned_article,
    get_owned_department,
    delete_owned_recipe,
    delete_owned_shopping_list,
    reorder_shopping_lists as sort_shopping_lists,
    reorder_items as sort_shopping_items,
    reorder_recipes as sort_recipes,
    reorder_recipe_lines as sort_recipe_lines,
    import_recipes as import_recipe_records,
    import_shopping_lists as import_list_records,
    query_owned_recipes,
    query_owned_shopping_lists,
    query_owned_shopping_items,
    query_owned_articles,
)
from mampio.services import create_recipe as save_recipe
from mampio.services import create_shopping_list as save_shopping_list
from mampio.services import generate_recipe_image as save_generated_image
from mampio.services import set_item_checked as mark_item_checked

logger = logging.getLogger(__name__)

# Claude takes tool results above about 150,000 characters out of the chat.
CHAT_PICTURE_SIDE = 600
CHAT_PICTURE_QUALITY = 80

# Room for the largest picture in base64 (4 characters for 3 bytes) and the rest of the request. The library's own
# limit of 4 MiB refuses pictures above 3 MB.
MAX_REQUEST_BYTES = MAX_IMAGE_BYTES * 4 // 3 + 1024 * 1024

RECIPE_CARD_URI = "ui://mampio/recipe-card.html"
# On a tool: the host draws its result with this card.
RECIPE_CARD_META = {"ui": {"resourceUri": RECIPE_CARD_URI}}


def _chat_cards() -> Apps:
    """Return the MCP Apps extension with the recipe card, which hosts that support it draw in the chat.

    The card is a static page without user data; it receives the tool result from the host.
    """
    apps = Apps()
    apps.add_html_resource(
        RECIPE_CARD_URI,
        (Path(__file__).parent / "mcp_recipe_card.html").read_text(encoding="utf-8"),
        name="recipe-card",
        title="Mampio recipe card",
        # The picture comes embedded in the tool result; the domain is for hosts that drop image blocks.
        csp=ResourceCsp(resource_domains=["https://app.mampio.com"]),
        prefers_border=False,
    )
    return apps


class RequireToken:
    """ASGI middleware that answers MCP requests without a valid Mampio token with 401.

    The 401 tells clients such as Claude that the server needs a key. It names only the Bearer scheme: a
    `resource_metadata` pointer would announce an OAuth sign-in, which Mampio does not have
    (docs/adr/0018-mcp-answers-401-without-a-token.md).
    """

    def __init__(self, app: ASGIApp, path: str) -> None:
        self.app = app
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass on requests with a valid token, and everything outside the MCP path."""
        if scope["type"] == "http" and scope["path"] == self.path:
            refusal = await anyio.to_thread.run_sync(_token_refusal, Headers(scope=scope).get("authorization"))
            if refusal is not None:
                response = JSONResponse(
                    {"error": "unauthorized", "error_description": refusal},
                    status_code=401, headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class StrictMCPServer(MCPServer):
    """Require a token over HTTP, and keep the SDK's generated tool-argument schemas strict at one boundary."""

    def streamable_http_app(self, *, streamable_http_path: str = "/mcp", **kwargs: Any) -> Starlette:  # pyright: ignore[reportIncompatibleMethodOverride]  # passes the SDK's keyword options through unchanged
        """Return the SDK's HTTP app, which `run` serves too, behind the token check."""
        app = super().streamable_http_app(streamable_http_path=streamable_http_path, **kwargs)
        app.add_middleware(RequireToken, path=streamable_http_path)
        return app

    def add_tool(self, fn: Callable[..., Any], name: str | None = None, **kwargs: Any) -> None:  # pyright: ignore[reportIncompatibleMethodOverride]  # passes the SDK's keyword options through unchanged
        """Register a tool that closes stale database connections around each call and rejects unknown arguments."""
        @wraps(fn)
        def database_call(*args, **call_kwargs):
            # MCP workers do not pass through Django's request/connection lifecycle.
            close_old_connections()
            try:
                return fn(*args, **call_kwargs)
            finally:
                connections.close_all()

        super().add_tool(database_call, name=name, **kwargs)
        tool = self._tool_manager.get_tool(name or fn.__name__)
        if tool is None:
            raise RuntimeError(f"Tool {name or fn.__name__} was not registered.")
        base = tool.fn_metadata.arg_model
        strict = create_model(base.__name__, __base__=base, __config__=ConfigDict(extra="forbid", str_strip_whitespace=True))
        tool.fn_metadata.arg_model = strict
        tool.parameters = strict.model_json_schema(by_alias=True)


mcp = StrictMCPServer(
    "Mampio",
    version="0.8.0",
    extensions=[_chat_cards()],
    instructions=(
        "Read and change shopping lists and recipes for the user authenticated by the request token. "
        "Do not invent a user id. Confirm the title, date, and items before creating a list. "
        "List tools return at most 50 records by default; page with limit and offset until a short page when all records are needed. "
        "Use summary=true when searching recipes or shopping lists, then get_recipe or get_shopping_list for full details. "
        "If an ID and a title/name are supplied together, they must identify the same object; conflicting selectors fail. "
        "Confirm the title, ingredients, and steps before creating a recipe. "
        "When checking an item off, use the list the user named, or today's list. "
        "When adding an item, use the named list or today's list; create today's list if none exists. "
        "When adding a recipe to a list, use the named list or today's list; create today's list if none exists. "
        "The meal planner holds one recipe each for breakfast, lunch and dinner per date; meal defaults to dinner, and setting a recipe replaces that meal's plan. "
        "List departments before assigning one and prefer their stable codes. "
        "Department names and English/German translations accept normalized spacing and conjunctions. "
        "If department_not_found or department_ambiguous is returned, ask the user which department they mean, then retry with the selected candidate code. "
        "Never choose an approximate match or create a department automatically. "
        "Omitting a department keeps the article default; an empty string explicitly clears it. "
        "To give a recipe a picture from a file or a generated image without a public URL, call set_recipe_image with the image as base64 (JPEG, PNG, WebP or GIF, at most 5 MB); clear_recipe_image removes the picture. "
        "Right after create_recipe, when the user did not provide a picture, call generate_recipe_image: Mampio then generates a photo of the dish itself. If it reports a limit or an error, tell the user and carry on without a picture. "
        "Show a Mampio recipe with the card and picture from get_recipe or generate_recipe_image; never search the web for pictures of it or show pictures from other sources. If it has no picture, offer generate_recipe_image instead. "
        "Use ISO dates. When copying a planned week, provide exactly one existing list_id or "
        "a title for a new list. Copying the week again adds the ingredients again."
    ),
)


class InputModel(BaseModel):
    """Base for tool arguments: unknown fields are rejected and strings are stripped."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ShoppingItemInput(InputModel):
    """One item to put on a shopping list created through MCP."""

    name: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)]
    quantity: Annotated[str, Field(max_length=QUANTITY_LIMIT)] = ""
    department: Annotated[str, Field(max_length=NAME_LIMIT)] | None = None
    checked: StrictBool = False
    position: Annotated[StrictInt, Field(ge=0, le=COUNT_LIMIT)] | None = None


class IngredientInput(InputModel):
    """One ingredient to put on a recipe created through MCP."""

    name: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)]
    quantity: Annotated[str, Field(max_length=QUANTITY_LIMIT)] = ""
    position: Annotated[StrictInt, Field(ge=0, le=COUNT_LIMIT)] | None = None


class StepInput(InputModel):
    """One preparation step to put on a recipe created through MCP."""

    text: Annotated[str, Field(min_length=1, max_length=STEP_LIMIT)]
    position: Annotated[StrictInt, Field(ge=0, le=COUNT_LIMIT)] | None = None


class RecipeUpdateInput(InputModel):
    """Only explicitly supplied fields are changed; null clears numeric values."""

    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)] = ""
    description: Annotated[str, Field(max_length=DESCRIPTION_LIMIT)] = ""
    image_url: Annotated[str, Field(max_length=IMAGE_URL_LIMIT)] = ""
    calories: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None
    protein: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None
    carbohydrates: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None
    fiber: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None
    fat: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None
    preparation_minutes: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None
    servings: Annotated[int, Field(ge=1, le=SERVINGS_LIMIT), BeforeValidator(clean_count)] | None = None
    ingredients: list[IngredientInput] = Field(default_factory=list)
    steps: list[StepInput] = Field(default_factory=list)


class NamedUpdateInput(InputModel):
    """Fields to change on a named record; only the fields sent are changed."""

    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)] = ""


class ArticleUpdateInput(NamedUpdateInput):
    """Fields to change on a saved article."""

    department: Annotated[str, Field(max_length=NAME_LIMIT)] = ""


class ShoppingItemUpdateInput(ArticleUpdateInput):
    """Fields to change on a shopping list item."""

    quantity: Annotated[str, Field(max_length=QUANTITY_LIMIT)] = ""
    checked: StrictBool = False


class DepartmentUpdateInput(NamedUpdateInput):
    """Fields to change on a department."""

    name: Annotated[str, Field(min_length=1, max_length=QUANTITY_LIMIT)] = ""


class ShoppingListUpdateInput(InputModel):
    """Fields to change on a shopping list; `items` replaces all items."""

    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)] = ""
    date: Date = Date.min
    icon: ShoppingList.Icon = ShoppingList.Icon.BASKET
    items: list[ShoppingItemInput] = Field(default_factory=list)


class RecipeImportInput(RecipeUpdateInput):
    # Required here though optional in the update input; pydantic allows tightening a field in a subclass.
    """One recipe to import; unlike an update, the title is required."""

    title: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)]  # pyright: ignore[reportGeneralTypeIssues]


class ShoppingListImportInput(InputModel):
    """One shopping list to import; the date defaults to today."""

    title: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)]
    date: Date = Field(default_factory=timezone.localdate)
    icon: ShoppingList.Icon = ShoppingList.Icon.BASKET
    items: list[ShoppingItemInput] = Field(default_factory=list)


RecordID = Annotated[StrictInt, Field(ge=1)]
ResultLimit = Annotated[StrictInt, Field(ge=1, le=MAX_LIST_LIMIT)]
ResultOffset = Annotated[StrictInt, Field(ge=0, le=COUNT_LIMIT)]


def _allowed_hosts() -> list[str]:
    """Hosts allowed to call the MCP server, from the environment or local defaults."""
    configured = os.environ.get("MCP_ALLOWED_HOSTS", "")
    hosts = [item.strip() for item in configured.split(",") if item.strip()]
    if hosts:
        return hosts
    hosts = ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
    for host in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(","):
        host = host.strip()
        if host:
            hosts.extend((host, f"{host}:*"))
    return hosts


def _allowed_origins() -> list[str]:
    """Origins allowed to call the MCP server, from the environment or local defaults."""
    configured = os.environ.get("MCP_ALLOWED_ORIGINS", "")
    origins = [item.strip() for item in configured.split(",") if item.strip()]
    if origins:
        return origins
    origins = ["http://localhost", "http://localhost:*", "http://127.0.0.1", "http://127.0.0.1:*"]
    for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(","):
        origin = origin.strip()
        if origin:
            origins.append(origin)
    return origins


def _authorization(ctx: Context) -> str | None:
    """Read the Authorization header from the MCP request, if one was sent."""
    request = ctx.request_context.request
    if request is None:
        return None
    return request.headers.get("authorization")


def _tool_error(error):
    detail = error.as_dict() if isinstance(error, ServiceError) else {"code": "invalid_input", "message": str(error)}
    return ToolError(json.dumps(detail, ensure_ascii=False))


def _run_update(ctx, changes, input_model, operation, **selection):
    user = user_from_authorization(_authorization(ctx))
    try:
        values = input_model.model_validate(changes).model_dump(exclude_unset=True)
        return operation(user, changes=values, **selection)
    except ValueError as error:
        raise _tool_error(error) from None


def _run_operation(ctx, operation, **selection):
    user = user_from_authorization(_authorization(ctx))
    try:
        return operation(user, **selection)
    except ValueError as error:
        raise _tool_error(error) from None


def _chat_picture(recipe: Recipe) -> Image | None:
    """Return the stored picture scaled down for a chat, or None without a (readable) picture."""
    if not recipe.image:
        return None
    try:
        with recipe.image.open("rb") as stored:
            data = reencode_image(stored.read(), max_side=CHAT_PICTURE_SIDE, quality=CHAT_PICTURE_QUALITY)
    except (OSError, ImageDownloadError):
        logger.exception("Could not read the picture of recipe %s", recipe.pk)
        return None
    return Image(data=data, format="webp")


def _payload_with_picture(recipe: Recipe) -> dict | list[dict | Image]:
    """Return the recipe's data, followed by its picture when it has one."""
    payload = _recipe_payload(recipe)
    picture = _chat_picture(recipe)
    return [payload, picture] if picture else payload


def _reorder_roots(ctx, ids, *, recipes):
    def operation(user):
        if recipes:
            sort_recipes(user, ids)
            return [_recipe_payload(recipe) for recipe in user.recipes.prefetch_related("ingredients", "steps")]
        sort_shopping_lists(user, ids)
        return [_shopping_list_payload(shopping_list) for shopping_list in user.shopping_lists.prefetch_related("items__department")]

    return _run_operation(ctx, operation)


def _reorder_recipe_children(ctx, recipe_id, line_ids, kind):
    def operation(user):
        recipe = get_owned_recipe(user, recipe_id=recipe_id)
        sort_recipe_lines(recipe, kind, line_ids)
        recipe.refresh_from_db()
        return _recipe_payload(recipe)

    return _run_operation(ctx, operation)


def _seconds_until_allowed(user: User) -> int | None:
    """Count one call by `user` against the REST API's throttles (one rule for both, `mampio.api.throttling`).

    Return None when the call is allowed, otherwise the whole seconds until the user may try again.
    """
    request = Request(HttpRequest())
    request.user = user
    view = APIView()
    waits = [throttle.wait() or 0 for throttle in view.get_throttles() if not throttle.allow_request(request, view)]
    return ceil(max(waits)) if waits else None


def _token_owner(authorization: str | None) -> User:
    """Resolve the Mampio user from an `Authorization: Bearer <token>` header; raises ToolError when it is wrong."""
    message = "Send the user's Mampio token in the Authorization header: Bearer <token>."
    scheme, _, key = (authorization or "").partition(" ")
    if scheme.lower() != "bearer":
        raise ToolError(message)
    key = key.strip()
    if not key:
        raise ToolError(message)
    user = ApiToken.user_for_key(key)
    if user is None:
        raise ToolError("The Mampio token is invalid.")
    return user


def _token_refusal(authorization: str | None) -> str | None:
    """Say why a request with this Authorization header is refused, or return None when its token is valid."""
    # Like the tools, this runs outside Django's request/connection lifecycle.
    close_old_connections()
    try:
        _token_owner(authorization)
    except ToolError as error:
        return str(error)
    finally:
        connections.close_all()
    return None


def user_from_authorization(authorization: str | None) -> User:
    """Resolve the Mampio user from an `Authorization: Bearer <token>` header and count the call against the
    user's API rate limits.

    Raises ToolError when the header or token is wrong, or when the user is over a rate limit.
    """
    user = _token_owner(authorization)
    wait = _seconds_until_allowed(user)
    if wait is not None:
        raise ToolError(f"Too many requests, try again in {wait} seconds.")
    return user


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    )
)
def create_shopping_list(
    title: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)],
    date: Date,
    ctx: Context,
    items: list[ShoppingItemInput] | None = None,
    icon: Annotated[str, Field(max_length=20)] = "",
) -> dict:
    """Create a shopping list for the authenticated user."""
    user = user_from_authorization(_authorization(ctx))
    normalized_items = [ShoppingItemInput.model_validate(item) for item in items or []]
    try:
        shopping_list = save_shopping_list(
            user,
            title=title.strip(),
            date=date,
            icon=icon,
            items=[item.model_dump(exclude_none=True) for item in normalized_items],
        )
    except ValueError as error:
        raise _tool_error(error) from None
    return _shopping_list_payload(shopping_list)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    )
)
def create_recipe(
    title: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)],
    ctx: Context,
    description: Annotated[str, Field(max_length=DESCRIPTION_LIMIT)] = "",
    image_url: Annotated[str, Field(max_length=IMAGE_URL_LIMIT)] = "",
    calories: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None,
    protein: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None,
    carbohydrates: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None,
    fiber: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None,
    fat: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None,
    preparation_minutes: Annotated[int, Field(ge=0, le=COUNT_LIMIT), BeforeValidator(clean_count)] | None = None,
    servings: Annotated[int, Field(ge=1, le=SERVINGS_LIMIT), BeforeValidator(clean_count)] | None = None,
    ingredients: list[IngredientInput] | None = None,
    steps: list[StepInput] | None = None,
) -> dict:
    """Create a recipe for the authenticated user. image_url, calories, protein, carbohydrates, fiber, fat, preparation_minutes and servings (the number of servings the quantities are for) are optional. An image_url is downloaded once and stored; if that fails, the recipe is still created and the response carries image_download_error."""
    user = user_from_authorization(_authorization(ctx))
    try:
        recipe = save_recipe(
            user,
            title=title,
            description=description,
            image_url=image_url,
            calories=calories,
            protein=protein,
            carbohydrates=carbohydrates,
            fiber=fiber,
            fat=fat,
            preparation_minutes=preparation_minutes,
            servings=servings,
            ingredients=[IngredientInput.model_validate(item).model_dump() for item in ingredients or []],
            steps=[StepInput.model_validate(item).model_dump() for item in steps or []],
        )
    except ValueError as error:
        raise _tool_error(error) from None
    return _recipe_payload(recipe)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def update_recipe(
    ctx: Context,
    changes: RecipeUpdateInput,
    recipe_id: Annotated[int, Field(ge=1)] | None = None,
    recipe_title: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
) -> dict:
    """Edit an owned recipe by id or unique title. Omitted changes are preserved. Null clears numeric values; empty strings clear description/image_url. A new image_url is downloaded and stored (image_download_error says why it failed). Supplied ingredients/steps replace the entire collection; [] clears it."""
    return _recipe_payload(_run_update(ctx, changes, RecipeUpdateInput, update_owned_recipe,
                                      recipe_id=recipe_id, recipe_title=recipe_title))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def update_shopping_item(item_id: Annotated[int, Field(ge=1)], changes: ShoppingItemUpdateInput, ctx: Context) -> dict:
    """Edit an owned shopping item by ID. Only supplied fields change; quantity replaces the old quantity. Empty quantity/department clears it. Checked state is preserved unless supplied."""
    return _item_payload(_run_update(ctx, changes, ShoppingItemUpdateInput, update_owned_shopping_item, item_id=item_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def update_shopping_list(list_id: Annotated[int, Field(ge=1)], changes: ShoppingListUpdateInput, ctx: Context) -> dict:
    """Edit an owned list's title, ISO date, icon or items. Omitted fields are preserved. Supplied items replace the collection; [] clears it. Never creates a list."""
    return _shopping_list_payload(_run_update(ctx, changes, ShoppingListUpdateInput, update_owned_shopping_list, list_id=list_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def list_articles(
    ctx: Context, q: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    department: Annotated[str, Field(max_length=NAME_LIMIT)] | None = None,
    limit: ResultLimit = DEFAULT_LIST_LIMIT, offset: ResultOffset = 0,
) -> list[dict]:
    """Search owned article names and filter by department code/name (empty means unassigned). Returns a bounded page; use offset for further pages."""
    records = _run_operation(ctx, query_owned_articles, q=q, department=department, limit=limit, offset=offset)
    return [_article_payload(article) for article in records]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def update_article(article_id: Annotated[int, Field(ge=1)], changes: ArticleUpdateInput, ctx: Context) -> dict:
    """Edit an owned article's name or default department. Omitted fields and existing list entries are preserved. Empty department clears it."""
    return _article_payload(_run_update(ctx, changes, ArticleUpdateInput, update_owned_article, article_id=article_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def update_department(department_id: Annotated[int, Field(ge=1)], changes: DepartmentUpdateInput, ctx: Context) -> dict:
    """Rename an owned department by ID. Its stable code, position and article/item references are preserved."""
    return department_data(_run_update(ctx, changes, DepartmentUpdateInput, update_owned_department, department_id=department_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def set_recipe_favorite(
    is_favorite: StrictBool, ctx: Context,
    recipe_id: Annotated[int, Field(ge=1)] | None = None,
    recipe_title: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
) -> dict:
    """Set an owned recipe's favorite state to true or false by ID or unique title. Repeated calls preserve the requested state."""
    user = user_from_authorization(_authorization(ctx))
    try:
        recipe = set_owned_recipe_favorite(user, is_favorite=is_favorite, recipe_id=recipe_id, recipe_title=recipe_title)
    except ValueError as error:
        raise _tool_error(error) from None
    return _recipe_payload(recipe)


def _decoded_image(image_base64: str) -> bytes:
    """Decode a base64 image; refuse oversize text before decoding and invalid base64 with a clear error."""
    check_image_size(len(image_base64) * 3 // 4 - image_base64[-2:].count("="))  # the decoded size
    try:
        return base64.b64decode(image_base64, validate=True)
    except (binascii.Error, ValueError):
        raise ServiceError(_("image_base64 is not valid base64."), field="image_base64") from None


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False))
def set_recipe_image(recipe_id: RecordID, image_base64: Annotated[str, Field(min_length=1)], ctx: Context) -> dict:
    """Set an owned recipe's picture from image data, e.g. a generated image without a public URL. image_base64 is the plain base64 of a JPEG, PNG, WebP or GIF file (no data: prefix, no line breaks), at most 5 MB decoded. The image is re-encoded as WebP of at most 1600 px and replaces the current picture; image_url is kept. Returns the updated recipe."""
    def operation(user):
        count_user_work("picture", user.pk)
        return _recipe_payload(set_owned_recipe_image(user, recipe_id=recipe_id, data=_decoded_image(image_base64)))

    return _run_operation(ctx, operation)


@mcp.tool(meta=RECIPE_CARD_META, annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=True))
def generate_recipe_image(recipe_id: RecordID, ctx: Context) -> dict | list[dict | Image]:
    """Generate an AI photo of the dish from an owned recipe's title and ingredient names and store it as its picture, marked as AI-generated. Call it right after create_recipe when the user did not provide a picture. Takes up to half a minute. Replaces an earlier generated picture, never the user's own; at most 3 per user and day. Returns the updated recipe and the picture."""
    def operation(user):
        return save_generated_image(user, recipe_id)

    return _payload_with_picture(_run_operation(ctx, operation))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def clear_recipe_image(recipe_id: RecordID, ctx: Context) -> dict:
    """Remove an owned recipe's picture (uploaded or downloaded). image_url is kept, so it is not downloaded again until it changes. Returns the updated recipe."""
    return _recipe_payload(_run_operation(ctx, clear_owned_recipe_image, recipe_id=recipe_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def delete_shopping_item(item_id: Annotated[int, Field(ge=1)], ctx: Context) -> dict:
    """Delete an owned shopping-list entry by ID. Its list and saved article remain. Missing or foreign IDs return an error."""
    user = user_from_authorization(_authorization(ctx))
    try:
        delete_owned_shopping_item(user, item_id=item_id)
    except ValueError as error:
        raise _tool_error(error) from None
    return {"item_id": item_id, "deleted": True}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def delete_completed_items(list_id: Annotated[int, Field(ge=1)], ctx: Context) -> dict:
    """Delete checked entries from an existing owned list. Return the deleted count; open entries and saved articles remain. Repeating on an unchanged list deletes zero."""
    user = user_from_authorization(_authorization(ctx))
    try:
        count = delete_completed_items_from_owned_list(user, list_id=list_id)
    except ValueError as error:
        raise _tool_error(error) from None
    return {"list_id": list_id, "deleted_count": count}


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def list_shopping_lists(
    ctx: Context, q: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    date_from: Date | None = None, date_to: Date | None = None,
    limit: ResultLimit = DEFAULT_LIST_LIMIT, offset: ResultOffset = 0, summary: StrictBool = False,
) -> list[dict]:
    """Search owned list titles and inclusive ISO date ranges. Returns a bounded page. Use summary=true to omit items, then get_shopping_list for details."""
    records = _run_operation(ctx, query_owned_shopping_lists, q=q, date_from=date_from, date_to=date_to,
                             limit=limit, offset=offset, summary=summary)
    return [_shopping_list_payload(record, summary=summary) for record in records]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def list_departments(
    ctx: Context, q: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    limit: ResultLimit = DEFAULT_LIST_LIMIT, offset: ResultOffset = 0,
) -> list[dict]:
    """Search owned department codes, names and translated labels. Returns a bounded page sorted by label. Prefer returned stable codes for writes."""
    return _run_operation(ctx, list_department_data, q=q, limit=limit, offset=offset)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def resolve_department(name: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)], ctx: Context) -> dict:
    """Resolve an owned department code/name/translation without writing. Ask the user to choose when candidates are returned."""
    user = user_from_authorization(_authorization(ctx))
    if not name.strip():
        raise ToolError(_("Enter a department name."))
    try:
        department = resolve_owned_department(user, name)
    except ValueError as error:
        raise _tool_error(error) from None
    if department is None:  # only for a blank name, rejected above
        raise ToolError(_("Enter a department name."))
    return department_data(department)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def list_recipes(
    ctx: Context, q: Annotated[str, Field(max_length=NAME_LIMIT)] = "", is_favorite: StrictBool | None = None,
    limit: ResultLimit = DEFAULT_LIST_LIMIT, offset: ResultOffset = 0, summary: StrictBool = False,
) -> list[dict]:
    """Search owned recipe titles, descriptions and ingredients; optionally filter favorite state. Returns a bounded page. Use summary=true to omit ingredients/steps, then get_recipe for details."""
    records = _run_operation(ctx, query_owned_recipes, q=q, is_favorite=is_favorite,
                             limit=limit, offset=offset, summary=summary)
    return [_recipe_payload(recipe, summary=summary) for recipe in records]


@mcp.tool(meta=RECIPE_CARD_META, annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def get_recipe(recipe_id: RecordID, ctx: Context) -> dict | list[dict | Image]:
    """Read one owned recipe by ID, including ingredients, steps, nutrition and image metadata. If the recipe has a picture, the result also carries it as an image, so there is no need to search the web for one."""
    return _payload_with_picture(_run_operation(ctx, get_owned_recipe, recipe_id=recipe_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def get_shopping_list(list_id: RecordID, ctx: Context) -> dict:
    """Read one existing owned shopping list by ID, including its items. Never creates a list."""
    return _shopping_list_payload(_run_operation(ctx, get_owned_shopping_list, list_id=list_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def get_shopping_item(item_id: RecordID, ctx: Context) -> dict:
    """Read one entry of an owned shopping list by its item ID."""
    return _item_payload(_run_operation(ctx, get_owned_shopping_item, item_id=item_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def get_article(article_id: RecordID, ctx: Context) -> dict:
    """Read one owned saved article by ID, including its default department code."""
    return _article_payload(_run_operation(ctx, get_owned_article, article_id=article_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def get_department(department_id: RecordID, ctx: Context) -> dict:
    """Read one owned department by ID, including its stable code, name and translated label."""
    return department_data(_run_operation(ctx, get_owned_department, department_id=department_id))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def list_shopping_items(
    ctx: Context, q: Annotated[str, Field(max_length=NAME_LIMIT)] = "", checked: StrictBool | None = None,
    list_id: RecordID | None = None, limit: ResultLimit = DEFAULT_LIST_LIMIT, offset: ResultOffset = 0,
) -> list[dict]:
    """Search owned entry names, optionally filtering checked state and an owned list_id. Returns a bounded page across shopping lists with list IDs."""
    records = _run_operation(ctx, query_owned_shopping_items, q=q, checked=checked, list_id=list_id,
                             limit=limit, offset=offset)
    return [_item_payload(item) for item in records]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def delete_recipe(recipe_id: RecordID, ctx: Context) -> dict:
    """Delete an owned recipe, its ingredients/steps and meal-plan references. Shopping lists remain. Missing/foreign IDs are errors."""
    _run_operation(ctx, delete_owned_recipe, recipe_id=recipe_id)
    return {"recipe_id": recipe_id, "deleted": True}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def delete_shopping_list(list_id: RecordID, ctx: Context) -> dict:
    """Delete an owned shopping list and its entries. Saved articles and recipes remain. Missing/foreign IDs are errors."""
    _run_operation(ctx, delete_owned_shopping_list, list_id=list_id)
    return {"list_id": list_id, "deleted": True}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def reorder_shopping_lists(list_ids: list[RecordID], ctx: Context) -> list[dict]:
    """Order all owned lists. Pass every current list ID exactly once in the desired order; returns ordered lists."""
    return _reorder_roots(ctx, list_ids, recipes=False)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def reorder_recipes(recipe_ids: list[RecordID], ctx: Context) -> list[dict]:
    """Order all owned recipes. Pass every current recipe ID exactly once in the desired order; returns ordered recipes."""
    return _reorder_roots(ctx, recipe_ids, recipes=True)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def reorder_shopping_items(list_id: RecordID, item_ids: list[RecordID], ctx: Context) -> dict:
    """Order one owned list's entries. Pass every current item ID exactly once; returns the updated list."""
    def operation(user):
        shopping_list = get_owned_shopping_list(user, list_id=list_id)
        sort_shopping_items(shopping_list, item_ids)
        shopping_list.refresh_from_db()
        return _shopping_list_payload(shopping_list)

    return _run_operation(ctx, operation)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def reorder_recipe_ingredients(recipe_id: RecordID, line_ids: list[RecordID], ctx: Context) -> dict:
    """Order an owned recipe's ingredients. Pass every current ingredient ID exactly once; returns the updated recipe."""
    return _reorder_recipe_children(ctx, recipe_id, line_ids, "ingredient")


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False))
def reorder_recipe_steps(recipe_id: RecordID, line_ids: list[RecordID], ctx: Context) -> dict:
    """Order an owned recipe's steps. Pass every current step ID exactly once; returns the updated recipe."""
    return _reorder_recipe_children(ctx, recipe_id, line_ids, "step")


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False))
def import_recipes(recipes: list[RecipeImportInput], ctx: Context) -> list[dict]:
    """Create a batch of owned recipes at the front in input order. Confirm records first. All-or-nothing; repeating creates additional recipes."""
    def operation(user):
        records = [RecipeImportInput.model_validate(record).model_dump(exclude_none=True) for record in recipes]
        check_import_size(recipes=records)
        count_user_work("import", user.pk)
        return [_recipe_payload(recipe) for recipe in import_recipe_records(user, records)]

    return _run_operation(ctx, operation)


@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False))
def import_shopping_lists(lists: list[ShoppingListImportInput], ctx: Context) -> list[dict]:
    """Create a batch of owned shopping lists at the front in input order. Confirm records first. All-or-nothing; repeating creates additional lists."""
    def operation(user):
        records = [ShoppingListImportInput.model_validate(record).model_dump(exclude_none=True) for record in lists]
        check_import_size(lists=records)
        count_user_work("import", user.pk)
        return [_shopping_list_payload(shopping_list) for shopping_list in import_list_records(user, records)]

    return _run_operation(ctx, operation)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def set_item_checked(
    ctx: Context,
    name: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    checked: StrictBool = True,
    list_id: Annotated[int, Field(ge=1)] | None = None,
    item_id: Annotated[int, Field(ge=1)] | None = None,
) -> dict:
    """Set checked state by owned item_id (preferred), or an unambiguous name and optional list_id. Never choose an arbitrary duplicate."""
    user = user_from_authorization(_authorization(ctx))
    try:
        item = mark_item_checked(user, name=name, checked=checked, list_id=list_id, item_id=item_id)
    except ValueError as error:
        raise _tool_error(error) from None
    return _item_payload(item)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    )
)
def add_item_to_list(
    name: Annotated[str, Field(min_length=1, max_length=NAME_LIMIT)],
    ctx: Context,
    quantity: Annotated[str, Field(max_length=QUANTITY_LIMIT)] = "",
    list_id: Annotated[int, Field(ge=1)] | None = None,
    list_title: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    department: Annotated[str, Field(max_length=NAME_LIMIT)] | None = None,
) -> dict:
    """Add an item to a list. Omit the list to use or create today's list."""
    user = user_from_authorization(_authorization(ctx))
    try:
        item = add_item_to_owned_list(
            user,
            name=name,
            quantity=quantity,
            list_id=list_id,
            list_title=list_title,
            department=department,
        )
    except ValueError as error:
        raise _tool_error(error) from None
    return _item_payload(item)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    )
)
def add_recipe_to_list(
    ctx: Context,
    recipe_id: Annotated[int, Field(ge=1)] | None = None,
    recipe_title: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    list_id: Annotated[int, Field(ge=1)] | None = None,
    list_title: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    servings: Annotated[int, Field(ge=1, le=SERVINGS_LIMIT), BeforeValidator(clean_count)] | None = None,
) -> dict:
    """Copy a recipe's ingredients onto a list. Omit the list to use or create today's list. Pass servings to scale the quantities from the recipe's own servings; the recipe must have servings set."""
    user = user_from_authorization(_authorization(ctx))
    try:
        shopping_list = add_recipe_to_owned_list(
            user,
            recipe_id=recipe_id,
            recipe_title=recipe_title,
            list_id=list_id,
            list_title=list_title,
            servings=servings,
        )
    except ValueError as error:
        raise _tool_error(error) from None
    return _shopping_list_payload(shopping_list)


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def get_meal_plan_week(ctx: Context, week: Date | None = None) -> dict:
    """Read a Monday–Sunday plan with seven days. Omit week for the current local week."""
    user = user_from_authorization(_authorization(ctx))
    try:
        return dict(meal_plan_week_data(user, week))
    except ValueError as error:
        raise _tool_error(error) from None


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def set_meal_plan_recipe(
    date: Date,
    ctx: Context,
    recipe_id: Annotated[int, Field(ge=1)] | None = None,
    recipe_title: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
    meal: MealPlanEntry.Meal = MealPlanEntry.Meal.DINNER,
) -> dict:
    """Plan an owned recipe by id or unique title for a meal (default dinner). Replaces that meal's recipe."""
    user = user_from_authorization(_authorization(ctx))
    try:
        return dict(plan_owned_recipe(user, date, recipe_id=recipe_id, recipe_title=recipe_title, meal=meal))
    except ValueError as error:
        raise _tool_error(error) from None


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=True,
        idempotent_hint=True,
        open_world_hint=False,
    )
)
def clear_meal_plan_day(date: Date, ctx: Context, meal: MealPlanEntry.Meal = MealPlanEntry.Meal.DINNER) -> dict:
    """Remove the planned recipe for one meal of a date (default dinner). An empty meal is unchanged."""
    user = user_from_authorization(_authorization(ctx))
    clear_planned_day(user, date, meal)
    return dict(meal_plan_slot_data(date, meal))


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False,
        destructive_hint=False,
        idempotent_hint=False,
        open_world_hint=False,
    )
)
def add_meal_plan_week_to_list(
    week: Date,
    ctx: Context,
    list_id: Annotated[int, Field(ge=1)] | None = None,
    title: Annotated[str, Field(max_length=NAME_LIMIT)] = "",
) -> dict:
    """Copy a week's ingredients to list_id OR a new list named title. Repeated calls add quantities again."""
    user = user_from_authorization(_authorization(ctx))
    try:
        target = add_meal_plan_to_owned_list(user, week, list_id=list_id, title=title)
    except ValueError as error:
        raise _tool_error(error) from None
    return _shopping_list_payload(target)


def main() -> None:
    """Refuse to start while migrations are unapplied, then serve the MCP endpoint."""
    from mampio.startup import ensure_migrations_applied

    ensure_migrations_applied()
    mcp.run(
        transport="streamable-http",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("MCP_PORT", "8001")),
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        max_request_body_size=MAX_REQUEST_BYTES,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=_allowed_hosts(),
            allowed_origins=_allowed_origins(),
        ),
    )


if __name__ == "__main__":
    main()
