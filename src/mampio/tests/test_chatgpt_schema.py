"""The reduced OpenAPI schema for a ChatGPT action: public, at most 30 operations with distinct names, and an
absolute server URL under which every path is a real API route."""

from typing import Any

import pytest
from django.test import Client
from django.urls import resolve, reverse

pytestmark = pytest.mark.django_db

METHODS = {"get", "post", "put", "patch", "delete"}


def _schema(client: Client, name: str) -> dict[str, Any]:
    response = client.get(reverse(name), HTTP_ACCEPT="application/json", secure=True)
    assert response.status_code == 200
    return response.json()


def _operations(schema: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (method.upper(), path): operation
        for path, item in schema["paths"].items()
        for method, operation in item.items()
        if method in METHODS
    }


def test_chatgpt_schema_is_public_and_names_the_absolute_api_url(client):
    schema = _schema(client, "api-schema-chatgpt")

    assert schema["servers"] == [{"url": "https://testserver/api/v1"}]


def test_every_chatgpt_path_is_a_real_api_route_under_the_server_url(client):
    schema = _schema(client, "api-schema-chatgpt")

    for path in schema["paths"]:
        concrete = "/api/v1" + path.replace("{id}", "1").replace("{date}", "2026-01-05")
        assert resolve(concrete).url_name, path


def test_chatgpt_schema_fits_the_action_limit_with_named_operations(client):
    operations = _operations(_schema(client, "api-schema-chatgpt"))

    assert len(operations) <= 30
    operation_ids = [operation["operationId"] for operation in operations.values()]
    assert len(set(operation_ids)) == len(operation_ids)
    summaries = [operation.get("summary") for operation in operations.values()]
    assert all(summaries)
    assert len(set(summaries)) == len(summaries)


def test_chatgpt_schema_leaves_out_replace_reorder_import_and_pictures_but_keeps_planning(client):
    operations = _operations(_schema(client, "api-schema-chatgpt"))

    paths = {path for _method, path in operations}
    assert not [path for path in paths if "reorder" in path or "import_json" in path or "/image/" in path]
    assert [key for key in operations if key[0] == "PUT"] == [("PUT", "/meal-planner/{date}/")]
    assert ("PATCH", "/recipes/{id}/") in operations
    assert ("POST", "/shopping-lists/") in operations


def test_full_schema_keeps_every_operation(client):
    full = _operations(_schema(client, "api-schema"))
    reduced = _operations(_schema(client, "api-schema-chatgpt"))

    assert "servers" not in _schema(client, "api-schema")
    assert {(method, "/api/v1" + path) for method, path in reduced} < set(full)
    for left_out in [
        ("PUT", "/api/v1/recipes/{id}/"),
        ("PUT", "/api/v1/recipes/{id}/image/"),
        ("DELETE", "/api/v1/recipes/{id}/image/"),
        ("POST", "/api/v1/recipes/reorder/"),
        ("POST", "/api/v1/recipes/import_json/"),
        ("POST", "/api/v1/shopping-lists/{id}/reorder/"),
    ]:
        assert left_out in full
    assert all(operation.get("summary") for operation in full.values())
