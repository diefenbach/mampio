# Mampio

[![CI](https://github.com/diefenbach/mampio/actions/workflows/ci-cd.yml/badge.svg?branch=main)](https://github.com/diefenbach/mampio/actions/workflows/ci-cd.yml)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdiefenbach%2Fmampio%2Fbadges%2Fcoverage.json)](https://github.com/diefenbach/mampio/actions/workflows/ci-cd.yml)
[![Docs](https://img.shields.io/website?url=https%3A%2F%2Fdocs.mampio.com&label=docs&up_message=docs.mampio.com)](https://docs.mampio.com)
[![Website](https://img.shields.io/website?url=https%3A%2F%2Fmampio.com&label=website&up_message=mampio.com)](https://mampio.com)

Mampio is a private app for shopping lists, recipes, and a weekly meal plan. Every account sees only its own data.
It runs at [app.mampio.com](https://app.mampio.com); the documentation is at [docs.mampio.com](https://docs.mampio.com).

## Features

- **Shopping lists** with quantities, grouped by department. Adding an item again merges the quantities; completed
  items move to the end of their department and can be hidden or deleted.
- **Articles**: every item name is remembered and suggested while typing, with a default department.
- **Recipes** with picture, nutrition, preparation time, servings, ingredients, and steps. Scale the ingredients to
  other servings and copy them onto a shopping list.
- **Meal planner**: breakfast, lunch and dinner for each day; copy a week's ingredients onto a list.
- **Import and export** of lists and recipes as JSON, and a recipe PDF.
- Works on phones; German interface, English source.

## REST API

Every web feature is also available at `/api/v1/`, authenticated with `Authorization: Bearer <token>` and limited to
the token's owner. Swagger UI is at `/api/v1/`, the OpenAPI schema at `/api/v1/schema/`.
See [API](https://docs.mampio.com/api.html).

## MCP server

AI assistants such as Claude use Mampio through its MCP server at `https://app.mampio.com/mcp`, with the same token.
Its 37 tools cover the same operations as the REST API. See [MCP](https://docs.mampio.com/mcp.html).

## Development

```sh
bin/setup   # dependencies, .env, local PostgreSQL, migrations
bin/run     # app at http://127.0.0.1:8050/, MCP server at http://127.0.0.1:8051/mcp
bin/test    # everything CI checks
```

Django 6.1 on Python 3.15, server-rendered templates with HTMX, Bootstrap, and PostgreSQL. Setup, production, JSON
formats, and conventions are in the [documentation](https://docs.mampio.com); agent rules in [`AGENTS.md`](AGENTS.md).

## License

BSD 3-Clause, see [`LICENSE`](LICENSE). Bundled third-party files keep their own licenses, which lie next to them in
`src/mampio/static/mampio/vendor/`.
