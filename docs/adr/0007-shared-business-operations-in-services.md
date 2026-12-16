# 0007. Shared business operations in services.py

**Status:** Accepted, 2026-10-30 (first commit, `AGENTS.md`)

## Context

Mampio has three entry points to the same data: the web UI, the REST API and the MCP server. If each implemented
its own rules, they would drift apart (scoping, validation, ordering, image handling).

## Decision

Business operations shared by the entry points live in [`mampio/services.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/services.py). Views, API
views and MCP tools stay thin: they parse input, call a service scoped to the user, and present the result. For
example, `search_recipes` narrows recipes by every word of a query; the recipe list
([`recipe_views.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/recipe_views.py)) uses it directly, and the API
([`api/views.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/api/views.py)) and MCP `list_recipes`
([`mcp_server.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/mcp_server.py)) through `query_owned_recipes`. Services raise `ServiceError` for
invalid input, which each entry point turns into its own error format.

## Alternatives considered

- **Logic in views and serializers:** quick at first, but duplicated three times.
- **Fat models:** fine for single-object rules, but operations span several models and need the user.

## Consequences

- Good: one place to test and change a rule; a parity test checks that MCP matches the API.
- Good: user scoping is enforced in one layer.
- Bad: `services.py` is a large module; deletes through the Django admin and cascades bypass it, so the image file
  cleanup uses a `post_delete` signal that calls the service helper ([#104](https://github.com/diefenbach/mampio/pull/104)).
