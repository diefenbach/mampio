# Mampio

[![CI](https://github.com/diefenbach/mampio/actions/workflows/ci-cd.yml/badge.svg?branch=main)](https://github.com/diefenbach/mampio/actions/workflows/ci-cd.yml)
[![Coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdiefenbach%2Fmampio%2Fbadges%2Fcoverage.json)](https://github.com/diefenbach/mampio/actions/workflows/ci-cd.yml)
[![Docs](https://img.shields.io/website?url=https%3A%2F%2Fdocs.mampio.com&label=docs&up_message=docs.mampio.com)](https://docs.mampio.com)
[![Website](https://img.shields.io/website?url=https%3A%2F%2Fmampio.com&label=website&up_message=mampio.com)](https://mampio.com)

A private, responsive shopping list application built with Django 5.2 LTS. It uses server-rendered Django templates, HTMX for small partial updates, Bootstrap 5.3, and SortableJS for ordering.

## Features

### Shopping lists

- Each user has their own lists. A list has a title, a date, and ordered items.
- An item has a name, a quantity, and a completed state. Drag the handle to reorder it.
- Check an item off with the checkbox or by tapping its name. The name and the quantity are then struck through.
- Hide completed items, or delete every completed item after confirmation.
- Adding an item whose name already exists updates that row. Matching ignores case and extra spaces.
- Quantities with the same unit are added. `1 l` plus `2 l` becomes `3 l`, and `6` plus `2` becomes `8`. A decimal comma is accepted, so `1,5 kg` plus `0,5 kg` becomes `2 kg`.
- A different unit stays beside the others. `1 l` plus `500 ml` stays `1 l, 500 ml`, and `2 packs` plus `2` stays `2 packs, 2`.
- Adding the item again clears its completed state, so it returns to the open list.

### Articles

- Every item name is saved once per user as an article.
- The item field suggests those saved articles while typing.
- The Articles page, next to Log out, lists them. Rename or delete an article there. Deleting it removes the suggestion and leaves items already on a list unchanged.

### Recipes

- Each user has their own recipes. A recipe has a title, a description, one picture, optional calories, protein, carbohydrates, fat, and preparation time, ordered ingredients, and ordered cooking steps.
- The picture is a file uploaded in the app, or an image URL supplied by the API, MCP, or JSON import. The uploaded file is shown when both are present.
- An ingredient has a name and a quantity, in the same way a shopping-list item does. A step is one block of text. Drag the handle to reorder either list.
- **Add to a shopping list** beside the back button opens a modal to choose an existing list or name a new one. **Add to list** copies the ingredients onto a shopping list that belongs to the same user. Choose an existing list, or enter a title to create one for today. The ingredient name and quantity are copied onto the new item.

### Meal planner

The recipe overview also offers cart and calendar buttons in the top-right corner of each recipe picture. They open the shopping-list and planner dialogs for that recipe.

- Beside the back button on a recipe’s detail page, **Plan recipe** opens a modal with the native datepicker. Choose a date and **Add to planner** to open that week. An existing recipe on the chosen day is replaced.

- Open **Meal planner** to plan one recipe per day, Monday through Sunday. Use the arrows to change weeks, or **Current week** to return to this week.
- Search recipe titles. All terms must occur in the title, regardless of order or capitalization. Choose a suggestion, then **Save**. Suggestions only include your own recipes. Use the arrow keys and Enter to select with the keyboard.
- After saving a day, only the linked recipe title and **Remove** are shown. **Remove** clears the day and brings back the recipe selection so you can choose another recipe.
- **Create shopping list from plan** copies the week's ingredients into an existing list or a new list for today. Matching ingredients and compatible quantities are merged using the normal shopping-list rules. A recipe planned on several days contributes its ingredients once per planned day.

### Web application

- Django 5.2 templates and class-based views. HTMX updates items in place. SortableJS is used only for reordering.
- Bootstrap 5.3, with touch targets large enough for a phone.
- English source strings. German is the default interface language.
- Sign-up with email confirmation or Google, email sign-in, password reset, logout, and the Django admin.
- A JSON import page at `/lists/import/` accepts the same document as the API. The format is described under [JSON import](#json-import).
- Recipes have the same shape at `/recipes/`, including `/recipes/import/`. The format is described under [Recipe JSON](#recipe-json).

### REST API

- Base path: `/api/v1/shopping-lists/`.
- Authentication is `Authorization: Bearer <token>` (RFC 6750). The older `Token <token>` scheme is no longer accepted. Every query is limited to the token owner.
- The view set creates, reads, updates, and deletes lists with nested items.
- `POST /api/v1/shopping-lists/{id}/reorder/` accepts `{"item_ids": [3, 1, 2]}`.
- `POST /api/v1/shopping-lists/import_json/` accepts `{"lists": [...]}` or a bare list. Each list needs `title`, `date` (`YYYY-MM-DD`), and `items` with `name` and optional `quantity`.
- The weekly planner lives at `/api/v1/meal-planner/`: read a week, PUT or DELETE a dated day, and POST `add-to-list/` to copy ingredients to a new or existing owned list. See `docs/api.md` for request formats.
- Recipes live at `/api/v1/recipes/` with the same token and the same user scope.
- `POST /api/v1/recipes/{id}/reorder-ingredients/` and `POST /api/v1/recipes/{id}/reorder-steps/` accept `{"line_ids": [3, 1, 2]}`.
- `POST /api/v1/recipes/import_json/` accepts `{"recipes": [...]}` or a bare list. The fields are described under [Recipe JSON](#recipe-json). An image file is not part of the JSON; send `image_url` or upload the file in the app.
- Swagger UI at `/api/v1/` and the OpenAPI schema at `/api/v1/schema/` are public. List and recipe operations stay authenticated.
- The web UI, the API, and MCP call the same operations in `mampio/services.py`.

### MCP server

- A second process of the same image serves streamable HTTP at `/mcp` on port `8001`.
- It authenticates the same DRF token. The tools have no user argument; records belong to the token owner.
- `list_shopping_lists` and `list_recipes` read the token owner's lists and recipes.
- MCP exposes the same business actions as REST, with 37 tools. Detail reads (`get_*`), recipe/list deletion, all five reorder actions, batch imports and complete list-item replacement are covered by automatic route-to-tool parity tests. See the [complete MCP tool reference](docs/mcp.md#tools).
- Collection reads in both interfaces support search, filters and `limit`/`offset` paging (50 records by default, at most 200 per page). Recipe/list queries offer compact `summary=true` results, with full details available through `get_*` or REST detail GET. See [collection queries](docs/api.md#collection-search-and-paging).
- `update_recipe` edits an owned recipe by `recipe_id` or unique `recipe_title`. Supply only fields to change in `changes`; omitted fields are preserved. Numeric `null` clears a value; supplied ingredient/step arrays replace the collection (`[]` clears it).
- `update_shopping_item`, `update_shopping_list`, `update_article` and `update_department` edit owned objects by ID with only the supplied `changes`. `list_articles` provides article IDs and defaults. `set_recipe_favorite` sets an explicit `is_favorite` boolean. See [MCP editing and REST equivalents](docs/mcp.md#updating-lists-items-and-defaults).
- `get_meal_plan_week`, `set_meal_plan_recipe`, `clear_meal_plan_day`, and `add_meal_plan_week_to_list` expose the same weekly planner through MCP. Week copying requires exactly one existing `list_id` or a new list `title`; repeated calls add quantities again.
- `set_item_checked` marks an item completed. Pass `list_id` when the name is on more than one list. `checked` defaults to `true`.
- `add_item_to_list` adds an item. Pass `list_id` or `list_title` to choose the list. Omit the list to use today's list, or create one titled Today.
- `add_recipe_to_list` copies a recipe's ingredients onto a list. Omit the list to use today's list, or create one titled Today. Pass `servings` to scale the quantities.
- `delete_shopping_item` removes an owned entry by ID; `delete_completed_items` removes checked entries from an owned list and returns the deleted count. REST equivalents and the item-addition/recipe-copy endpoints are documented under [Shopping actions](docs/api.md#shopping-actions-and-article-defaults).
- Confirm `title`, an ISO `date`, and `items` before creating a list.
- Confirm `title`, `ingredients`, and `steps` before creating a recipe. `image_url`, `calories`, `protein`, `carbohydrates`, `fat`, `preparation_minutes`, and `servings` are optional.
- Host and origin checks use `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`. Override them with `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS`.
- In production, Nginx proxies `/mcp` to the MCP container. The process does not call the HTTP API. It uses the shared database and service layer.

### Runtime

- PostgreSQL is configured with `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT`.
- The container runs Gunicorn on port `8000`, applies migrations, and collects static files into the shared Nginx volume.
- pytest covers models, services, views, API, permissions, translations, and browser flows.

## JSON import

Open **Import JSON** on the list overview, or `POST` the same document to `/api/v1/shopping-lists/import_json/` with `Authorization: Bearer <token>`.

The body is either an object with a `lists` array or the array itself. Every list in the document is created for the signed-in user.

```json
{
  "lists": [
    {
      "title": "Weekend shop",
      "date": "2026-11-01",
      "items": [
        {"name": "Oat milk", "quantity": "2 l"},
        {"name": "Apples", "quantity": "1 kg", "checked": false}
      ]
    }
  ]
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `title` | yes | List title |
| `date` | yes | Shopping date, `YYYY-MM-DD` |
| `items` | no | Items on that list. Omit it for an empty list. |
| `items[].name` | yes | Item name |
| `items[].quantity` | no | Quantity text, for example `500 g` or `2 pieces`. An empty string is allowed. |
| `items[].checked` | no | `true` when the item is already completed. Defaults to `false`. |
| `items[].position` | no | Order on the list, starting at `1`. Items keep the array order when this is omitted. |

`id`, `created_at`, and `updated_at` are returned by the API and ignored on import.

## Recipe JSON

Open **Import JSON** on the recipe overview, or `POST` the same document to `/api/v1/recipes/import_json/` with `Authorization: Bearer <token>`.

The body is either an object with a `recipes` array or the array itself. Every recipe in the document is created for the signed-in user.

```json
{
  "recipes": [
    {
      "title": "Pancakes",
      "description": "Sunday breakfast",
      "image_url": "https://example.com/pancakes.jpg",
      "calories": 450,
      "protein": 12,
      "carbohydrates": 55,
      "fat": 18,
      "preparation_minutes": 25,
      "servings": 2,
      "ingredients": [
        {"name": "flour", "quantity": "200 g"},
        {"name": "eggs", "quantity": "2"}
      ],
      "steps": [
        {"text": "Mix the batter."},
        {"text": "Fry until golden."}
      ]
    }
  ]
}
```

| Field | Required | Meaning |
| --- | --- | --- |
| `title` | yes | Recipe title |
| `description` | no | Longer text. An empty string is allowed. |
| `image_url` | no | `http` or `https` address of a picture. Shown when no file has been uploaded. |
| `calories` | no | Whole number of kilocalories. Omit it or send `null` when unknown. |
| `protein` | no | Whole number of grams of protein. Omit it or send `null` when unknown. |
| `carbohydrates` | no | Whole number of grams of carbohydrates. Omit it or send `null` when unknown. |
| `fat` | no | Whole number of grams of fat. Omit it or send `null` when unknown. |
| `preparation_minutes` | no | Whole number of minutes. Omit it or send `null` when unknown. |
| `servings` | no | Number of servings the quantities are for, 1 to 100. The recipe page and adding to a list can scale the quantities from it. Omit it or send `null` when unknown. |
| `ingredients` | no | Ordered ingredients. Omit it for a recipe without ingredients. |
| `ingredients[].name` | yes | Ingredient name |
| `ingredients[].quantity` | no | Quantity text, for example `500 g` or `2`. An empty string is allowed. |
| `ingredients[].position` | no | Order, starting at `1`. Ingredients keep the array order when this is omitted. |
| `steps` | no | Ordered cooking steps |
| `steps[].text` | yes | One step |
| `steps[].position` | no | Order, starting at `1`. Steps keep the array order when this is omitted. |

Recipe responses expose only `picture_url` for images: the uploaded file address when one exists, otherwise the saved external URL, or an empty string. `image_url` is a write-only input for creation, editing and imports. `id`, `picture_url`, `created_at`, and `updated_at` are read-only response metadata and must be omitted from imports.

## Local development

```sh
bin/setup   # dependencies, .env with new secrets, local PostgreSQL (Docker), migrations; safe to run again
bin/run     # app at http://127.0.0.1:8050/, MCP server at http://127.0.0.1:8051/mcp
bin/test    # everything CI checks: ruff, pyright, Sphinx, JavaScript, pytest with browser tests, PostgreSQL regressions
```

Create a user once with `uv run --env-file .env python src/manage.py createsuperuser`. The local PostgreSQL listens
on `127.0.0.1:5450` and keeps its data in the Docker volume `mampio_postgres`; `docker compose stop` stops it.

## Production: existing iqpp Compose stack

The image is built as `registry.iqpp.de/iqpp/mampio:latest` and listens internally on port `8000`. It is added to the existing `iqpp_prod` Compose stack. Compose loads `./mampio/.env` through `env_file`; Django reads only standard environment variables.

The production environment file requires at least:

```dotenv
DJANGO_SECRET_KEY=<long-random-value>
DJANGO_ALLOWED_HOSTS=app.mampio.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://app.mampio.com
POSTGRES_DB=mampio
POSTGRES_USER=<user>
POSTGRES_PASSWORD=<password>
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
```

The container runs migrations and `collectstatic` when it starts. The output is placed in a shared `mampio_static` volume that Nginx serves at `/static/`. Uploaded recipe pictures are stored in `mampio_media` and served at `/media/`. Do not commit `src/staticfiles/` or `src/media/`.

The MCP server is a second process from the same image. It listens on port `8001` at `/mcp` and creates lists for whichever user owns the DRF token on that request. Publish it only through Nginx, on the internal Docker network:

```yaml
command: ["python", "-m", "mampio.mcp_server"]
```

```nginx
location /mcp {
    proxy_pass http://mampio-mcp:8001;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Authorization $http_authorization;
    proxy_buffering off;
}
```

Clients call `https://app.mampio.com/mcp` with `Authorization: Bearer <token>`. There is no user argument. `DJANGO_ALLOWED_HOSTS` is accepted as the MCP host allowlist. Override it with `MCP_ALLOWED_HOSTS` when the proxy host differs.

## API

Create a token, for example through Django admin or the shell:

```sh
uv run --env-file .env python src/manage.py drf_create_token <email>
```

Example:

```sh
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8050/api/v1/shopping-lists/
curl -X POST -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"lists":[{"title":"Pasta","date":"2026-10-30","items":[{"name":"Pasta","quantity":"500 g"}]}]}' \
  http://127.0.0.1:8050/api/v1/shopping-lists/import_json/
```

The API accepts and returns lists with nested items. The import document is the [JSON import](#json-import) format. Shopping-list endpoints are restricted to the authenticated user. Open `http://127.0.0.1:8050/api/v1/` in a browser for Swagger UI. The OpenAPI document is at `http://127.0.0.1:8050/api/v1/schema/`.

`bin/run` starts the MCP server next to the app at `http://127.0.0.1:8051/mcp`. Create a token with `drf_create_token` and send it as `Authorization: Bearer <token>`.

## Documentation

Sphinx sources live in `docs/`. They are published at https://docs.mampio.com.

```sh
uv sync --all-groups
uv run sphinx-build -W -b html docs docs/_build/html
```

Open `docs/_build/html/index.html`. Publish them with `scripts/deploy-docs.sh mampio` in `iqpp_prod`.

## Quality

Bootstrap, Bootstrap Icons, HTMX, and SortableJS are served from committed local
vendor assets. Node.js 24 or newer is needed only for JavaScript checks and vendor
updates. Use `npm ci --ignore-scripts` to install the locked packages, then
`npm run vendor:build` to regenerate assets and `npm run vendor:check` to verify
them. See [development documentation](docs/development.md#vendor-assets) for the
copy list, licenses, source-map policy, and update workflow.

```sh
uv run pytest
```

The suite runs in parallel through pytest-xdist. Browser tests are located in `e2e/` and run automatically with pytest. Install Chromium once:

```sh
uv run playwright install chromium
```

To run browser tests only:

```sh
uv run pytest e2e
```

The web UI, the API, and MCP call the same operations in `mampio/services.py`.
