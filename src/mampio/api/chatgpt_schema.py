"""A reduced OpenAPI schema for a ChatGPT custom GPT action.

ChatGPT actions accept at most 30 operations and need a `servers` entry, so this schema leaves out the
operations an assistant does not need (full replacement with PUT next to PATCH, reordering, JSON import, recipe pictures)
and names the API's absolute base URL. A PUT stays only where no PATCH does the same. Everything else comes from the normal schema of the same views.
"""

from typing import Any

from django.http import HttpRequest
from drf_spectacular.views import SpectacularAPIView
from rest_framework.permissions import AllowAny

API_PREFIX = "/api/v1"
# The native app's endpoints (docs/sync.md) are no assistant actions: signing out a device, deleting the account, sync.
_LEFT_OUT_PATH_PARTS = ("/reorder", "/import_json/", "/image/", "/auth/token/", "/account/delete/", "/sync/")

Endpoint = tuple[str, str, str, Any]


def leave_out_endpoints(endpoints: list[Endpoint], **kwargs: Any) -> list[Endpoint]:
    """Drop the reorder, JSON import, recipe picture and native app endpoints, and PUT where PATCH does the same.

    A drf-spectacular preprocessing hook. PUT stays where it is the only way to write, as in the meal planner.
    """
    patchable = {path for path, _regex, method, _callback in endpoints if method == "PATCH"}
    return [
        (path, path_regex, method, callback)
        for path, path_regex, method, callback in endpoints
        if not (method == "PUT" and path in patchable) and not any(part in path for part in _LEFT_OUT_PATH_PARTS)
    ]


def add_server(result: dict[str, Any], generator: Any, request: HttpRequest | None, public: bool) -> dict[str, Any]:
    """Name the absolute base URL of the API as the only server (a drf-spectacular postprocessing hook)."""
    if request is not None:
        result["servers"] = [{"url": request.build_absolute_uri(API_PREFIX)}]
    return result


class ChatGPTSchemaView(SpectacularAPIView):
    """Serve the reduced schema publicly, like the normal one, for "Import from URL" in the GPT editor."""

    permission_classes = [AllowAny]
    custom_settings = {
        "PREPROCESSING_HOOKS": ["mampio.api.chatgpt_schema.leave_out_endpoints"],
        "POSTPROCESSING_HOOKS": [
            "drf_spectacular.hooks.postprocess_schema_enums",
            "mampio.api.chatgpt_schema.add_server",
        ],
        "SCHEMA_PATH_PREFIX": API_PREFIX,
        "SCHEMA_PATH_PREFIX_TRIM": True,
    }
