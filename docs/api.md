# REST API

Base path: `/api/v1/`. Authentication is `Authorization: Bearer <token>` (RFC 6750). The older `Token <token>` scheme is no longer accepted. Every list, recipe, and meal-plan query is limited to the token owner.

Each user creates, replaces and deletes their own token under **Settings → API & assistants** in the web app (see {doc}`usage`); a user has at most one token, and replacing it stops the old one at once. Mampio stores only a hash of the token and shows the token itself once, right after creating it. The same token works for the MCP server.

The native app does not use this token. Each device that signs in through the app gets its own access token (starting with `mpa_`), sent the same way; it works only for the REST API, not for MCP. Writes accept an `Idempotency-Key` header so a retry is not carried out twice, and `GET /api/v1/sync/changes/` returns what changed since the last sync. {doc}`sync` describes the sign-in, the tokens, the change feed and the idempotency keys.

Swagger UI is public at `/api/v1/`. The OpenAPI document is at `/api/v1/schema/`. List and recipe operations stay authenticated. A token entered there under **Authorize** is not stored: reloading or closing the page forgets it.

## ChatGPT actions

`/api/v1/schema/chatgpt/` is a public, reduced OpenAPI document for a ChatGPT custom GPT action, which accepts at most 30 operations and needs the server URL. It is generated from the same views as the full schema and differs in three ways:

- `servers` names the absolute API URL of the request (`https://app.mampio.com/api/v1` in production), and the paths are relative to it.
- It leaves out `PUT` wherever `PATCH` does the same (the meal planner's `PUT` stays), the reorder endpoints, the JSON imports, the recipe picture endpoints and the native app's endpoints ({doc}`sync`): 29 operations remain.
- Every operation has a unique `operationId` and a short summary, which ChatGPT uses to choose an action.

**Help → Connect an AI assistant → ChatGPT** in the web app walks through the setup; `docs/chatgpt/README.md` in the repository has the same steps.

All business actions listed here have MCP equivalents, including detail reads, root deletion, ordering, collection replacement and batch imports. See {doc}`mcp` for tool names and input examples. Automated tests check that every registered REST business action maps to an available MCP tool.

## Rate limits

Each user has one budget for all API requests: at most **120 requests per minute** and **5,000 requests per day**. Anonymous requests, which only the Swagger UI and the OpenAPI document accept, are limited to **30 per minute** per client IP. A request over a limit gets HTTP 429 with a `Retry-After` header giving the seconds to wait, and is not carried out:

```json
{"detail": "Request was throttled. Expected available in 45 seconds."}
```

Expensive work has limits of its own, counted together for the web app and the API: **30 imports** (adding a planned week to a list counts as one) and **100 pictures** (uploads, downloads from an image URL and generated ones) per user and hour. Over the import limit, or for an upload over the picture limit, the answer is HTTP 429 with `Retry-After` and the code `too_many_requests`; the same answer comes when the server is already busy with other pictures. A recipe saved with an `image_url` at that moment is still saved, and `image_download_error` says why it has no picture. A 429 is not stored for an `Idempotency-Key`, so the request can be repeated with the same key. Reads of very many recipes (more than about a million characters of steps and ingredient names in one answer) run **one at a time** for the whole server: while one runs, another such `GET /api/v1/recipes/`, `POST /api/v1/recipes/reorder/` or `GET /api/v1/sync/changes/` gets the same answer with `Retry-After: 10`; ask for a smaller page with `limit` or use `summary=true`. The public page of a shared recipe answers 60 requests per minute and client IP.

The MCP server applies the same limits per user (see {doc}`mcp`). The counts are kept in memory by each process: the API and the MCP server count separately, and a restart resets them.

## Collection search and paging

Collection GET routes return JSON arrays as before, with a bounded page of **50 records by default**. Pass `limit` (1–200) and `offset` (0–2,147,483,647) for explicit pages. To read all matches, increase offset by the requested limit until a page contains fewer records than the limit. Filtering happens before paging; results retain their normal stable ordering. An offset beyond the results returns `[]`.

| Collection | Additional query parameters |
| --- | --- |
| `/api/v1/recipes/` | `q` searches titles, descriptions and ingredient names; `is_favorite=true/false` filters favorite state; `summary=true` omits ingredients and steps. |
| `/api/v1/shopping-lists/` | `q` searches titles; `date_from` and `date_to` select inclusive ISO date bounds; `summary=true` omits items. |
| `/api/v1/shopping-items/` | `q` searches names; `checked=true/false` filters state; `list_id` selects an owned list. |
| `/api/v1/articles/` | `q` searches names; `department` selects an owned code/name, with an empty string selecting unassigned defaults. |
| `/api/v1/departments/` | `q` searches codes, stored names and the current translated labels. |

All collections accept `q`, `limit` and `offset`. Search is case-insensitive and requires every whitespace-separated term to match. Omitted boolean filters include both states. Invalid ranges, flags, unknown parameters and limits are rejected; a foreign or missing item-filter `list_id` returns 404. All searches remain scoped to the authenticated user.

`summary=false` is the default, preserving the previous full-record shape within each page. Compact recipe/list pages skip loading their child collections; detail GET routes always return the full object. For example, `GET /api/v1/recipes/?q=tofu&is_favorite=true&summary=true&limit=10&offset=0` finds ten compact favorite matches. Use the selected ID with `GET /api/v1/recipes/{id}/` for ingredients and steps. Reorder operations still require **all** IDs in the relevant collection; gather all pages before reordering a large collection.

## Shared input and update contract

REST and MCP use the same business validation and record projections (with one exception, the `ingredients` of recipe steps, below). Requests accept only writable fields: unknown fields and attempts to submit read-only metadata are rejected. Names and titles cannot consist only of whitespace; supplied ingredients and steps cannot contain blank names/text. Invalid input leaves existing records and their children unchanged.

In REST responses, each step of a recipe also has the read-only field `ingredients`: the ingredients its text names, as the web cooking mode shows them, for example `[{"index": 0, "quantity": "2 EL", "partly": false}]`. `index` is the 0-based position in the recipe's `ingredients`; `quantity` is the one the step gives, else the ingredient's full quantity, else `""` (also for a partly used ingredient whose full quantity has no number, such as "nach Geschmack"); `partly` is true when the step gives no quantity and other steps use the ingredient too. For "den restlichen Oregano" the quantity is the word `remaining` in the language of the request. Like `id`, the field cannot be sent back: leave it out of `steps` when you write. MCP results and the JSON export do not have it.

Recipe descriptions are limited to 5,000 characters, names/titles to 255, ingredient quantities to 100, step text to 2,000, and image URLs to 500. Nutrition (`calories`, `protein`, `carbohydrates`, `fiber`, `fat`, each for the whole dish) and preparation time accept whole numbers from 0 to 2,147,483,647 or explicit null; booleans and fractional values are rejected. Checked and favorite states require JSON booleans.

A recipe has at most 100 ingredients and 100 steps, a shopping list at most 500 items; {doc}`json` lists the limits of one import. One account holds at most 2,000 recipes with 50,000 ingredients and steps together, 1,000 shopping lists with about 50,000 items together, 5,000 saved articles and 50 departments. Input over a limit gets HTTP 400 with the code `limit_reached`, and nothing is stored. At 5,000 saved articles, new items are still added to lists but no longer remembered as articles.

Recipe PATCH operations lock the current owned record and write only supplied fields. An intervening update to another field is retained even when the PATCH serializer was initialized with an older object. Supplied child arrays still replace their collection atomically; an empty array intentionally clears it.

Business errors expose a stable `code`: `invalid_input`, `not_found`, `quantity_overflow`, `department_not_found` or `department_ambiguous`. Missing and foreign objects return HTTP 404, including planner recipe/list selections. Validation errors return 400 and retain field details. MCP business errors encode the corresponding code and message as JSON tool-error text; SDK argument validation may also report schema errors.

When both an ID and a title/name are provided, the supplied name must match the selected object after case-insensitive whitespace normalization. Contradictions return HTTP 400 / MCP error code `selection_mismatch` without changing data. This applies to recipe selections, target list selections and the MCP checked-state convenience selector. Omit the name when selecting solely by ID.

Checked-only item PATCH operations and MCP `set_item_checked` use the same update service. They preserve quantities, departments and article defaults, and do not recreate deleted saved articles.

List and recipe responses share their record shapes with MCP: IDs, positions and timestamps are included, recipe children have IDs/positions, and recipe responses expose only `picture_url` for images. The external `image_url` remains a write-only input for creation, editing and imports; `image` is not exposed. `picture_url` is always a stored image (uploaded, or downloaded from `image_url`) or an empty string, never the external address. A new or changed `image_url` is downloaded once while the request is saved; when that fails, the recipe is still saved without a picture and the response carries `image_download_error` with the reason. REST recipe responses also carry the read-only boolean `image_ai_generated`: true when the picture was generated by AI, false for any other picture and without one, so that a client can label it; MCP leaves it out. REST resolves stored image paths to absolute URLs; MCP exposes their stored media paths. These are metadata additions to MCP responses. Send writable fields rather than echoing a full response into an update request.

## Departments

`GET /api/v1/departments/` lists only the token owner's departments, sorted by their displayed labels. Each entry contains `id`, the stable `code`, the stored `name`, and the translated `label`.

`GET /api/v1/departments/resolve/?query=Obst%20und%20Gem%C3%BCse` resolves a code or name without changing anything. An unambiguous match returns the same department metadata. Both GET endpoints are read-only. `PATCH /api/v1/departments/{id}/` accepts `{"name": "Chilled food"}` to rename a department while retaining its stable code, position and all references.

Shopping items accept a department code or name in `department`; responses always contain its stable code. Exact codes take precedence. Otherwise, saved names and their translations in the configured languages are compared after normalizing case, whitespace, punctuation, conjunctions (`&`, `/`, `+`, `and`, `und`), and umlaut spellings such as `ü`/`ue`. No aliases are stored. Renaming a department preserves its code and does not retain its former name as an alias.

Omit `department` to use the saved article default. Send `"department": ""` to explicitly clear the assignment and update the article default.

An unknown or ambiguous department returns HTTP 400 with `code` (`department_not_found` or `department_ambiguous`), `query`, `message`, and `candidates`. Candidates contain only owned departments, with `code`, `name`, and `label`. Similar names are suggestions, never automatic assignments. Ask the user to choose a candidate and retry with its code. An unresolved request does not create departments or partially save a list, import, or replacement collection.

A resolver error looks like this. For nested shopping items, `items` is an object keyed by the position (as a string, counting from 0) of each item that failed, so the second item's error is under `items["1"].department`; valid items are left out:

```json
{
  "department": {
    "code": "department_not_found",
    "query": "Obst",
    "message": "Invalid department. No exact match was found; choose a saved code.",
    "candidates": [
      {"code": "produce", "name": "Fruit & vegetables", "label": "Fruit & vegetables"}
    ]
  }
}
```

## Shopping lists

- Collection: `/api/v1/shopping-lists/`
- The view set creates, reads, updates, and deletes lists with nested items.
- `POST /api/v1/shopping-lists/{id}/reorder/` accepts `{"item_ids": [3, 1, 2]}`.
- `POST /api/v1/shopping-lists/import_json/` accepts `{"lists": [...]}` or a bare list. See {doc}`json`.

## Shopping actions and article defaults

| Method | Path | Input / result |
| --- | --- | --- |
| POST | `/api/v1/shopping-lists/{id}/add-item/` | `name`, optional `quantity` and `department`. Returns the added/merged item with HTTP 200. |
| DELETE | `/api/v1/shopping-items/{id}/` | Deletes one owned entry; returns 204. Missing/foreign IDs return 404. |
| POST | `/api/v1/shopping-lists/{id}/delete-completed/` | No body required. Returns `{"list_id": 12, "deleted_count": 3}`. |
| POST | `/api/v1/recipes/{id}/add-to-list/` | Optional `list_id` or `list_title`, optional `servings` to scale the quantities from the recipe's own servings (the recipe must have them); returns the resulting list and items with HTTP 200. |

Adding an item merges compatible quantities into an existing line with the same normalized name and reopens it. It preserves the article default when `department` is omitted or null; `""` clears it. Recipe copying uses the same quantity rules. A recipe-copy `list_id` must identify an existing owned list; a title finds or creates a named list; omitting both uses or creates today's list. When both selectors are supplied, the title must match the selected list or the request returns `selection_mismatch`. **Repeating either addition operation adds quantities again.** Invalid departments and quantity overflow return 400 and roll back the entire operation, including defaults, previously copied ingredients and a newly created target list.

Both deletion operations retain the shopping list and saved articles. Bulk deletion removes only checked entries on the selected owned list; repeating it on an unchanged list returns zero.

`GET /api/v1/shopping-items/` and `GET /api/v1/articles/` provide owned IDs. Their detail routes support GET, PUT and PATCH. Item PATCH accepts `name`, `quantity`, `department` and `checked`; article PATCH accepts `name` and `department`. Omitted fields remain unchanged. Item quantity updates replace the amount; article-default updates leave existing shopping entries unchanged.

```sh
curl -H "Authorization: Bearer <token>" http://127.0.0.1:8050/api/v1/shopping-lists/
curl -X POST -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"lists":[{"title":"Pasta","date":"2026-10-30","items":[{"name":"Pasta","quantity":"500 g"}]}]}' \
  http://127.0.0.1:8050/api/v1/shopping-lists/import_json/
```

## Replacement collections

For shopping-list and recipe updates, omitted `items`, `ingredients`, or `steps`
stay unchanged. A supplied collection replaces the entire corresponding
collection, including during PATCH. Each supplied item/ingredient requires a
`name`; each supplied step requires `text`. Incomplete replacement children
return field-specific HTTP 400 errors without changing existing data. An explicit
empty array (`[]`) intentionally clears that collection.

List/recipe creation and replacement run in transactions, so failed child writes
roll back metadata and children together. Accumulated shopping quantities must
fit the 100-character limit; overflow returns a validation error rather than
truncating data. Automatic addition applies only to simple decimal amounts with
compatible units. Fractions, mixed numbers and ranges are preserved as separate
quantity expressions, including repeated contributions.

Item/ingredient/step reorder requests must contain every current child ID exactly
once. Missing, duplicate and foreign IDs are rejected without changing order.

## Recipes

- Collection: `/api/v1/recipes/`
- The same token and the same user scope as shopping lists.
- `POST /api/v1/recipes/{id}/reorder-ingredients/` and `POST /api/v1/recipes/{id}/reorder-steps/` accept `{"line_ids": [3, 1, 2]}`.
- `POST /api/v1/recipes/import_json/` accepts `{"recipes": [...]}` or a bare list. An image file is not part of the JSON; send `image_url`, or upload the file afterwards with `PUT /api/v1/recipes/{id}/image/`.
- `PUT /api/v1/recipes/{id}/image/` uploads a picture as `multipart/form-data` with the file in the field `image` and returns the recipe. The file must be a JPEG, PNG, WebP or GIF image of at most 5 MB; it is re-encoded as WebP of at most 1600 px per side (metadata removed) and replaces the current picture, whose file is deleted. `image_url` is kept, as when uploading in the app. Too large files or files that are not images return HTTP 400 with the reason in `detail` and `image`; another user's recipe returns 404.
- `DELETE /api/v1/recipes/{id}/image/` removes the picture (uploaded or downloaded) and its file and returns the recipe. `image_url` is kept, so it is not downloaded again until it changes.
- `POST /api/v1/recipes/{id}/favorite/` accepts `{"is_favorite": true}` or `false` and returns the recipe. Recipe responses expose the read-only `is_favorite` state; this action sets it explicitly rather than toggling it.


Uploading an image from a script:

```bash
curl -X PUT \
  -H "Authorization: Bearer <token>" \
  -F "image=@soup.png" \
  http://127.0.0.1:8050/api/v1/recipes/12/image/
```

## Meal planner

All planner endpoints use the same authentication and services as the web planner.

| Method | Path | Input | Result |
| --- | --- | --- | --- |
| GET | `/api/v1/meal-planner/` | Optional `week=YYYY-MM-DD` query parameter | A Monday–Sunday week with seven days and their meals; omitted means the current local week. |
| PUT | `/api/v1/meal-planner/{date}/` | `{"recipe_id": 12, "meal": "lunch"}` | Assign or replace the recipe of one meal of that date. `meal` is `breakfast`, `lunch` or `dinner` and defaults to `dinner`. Repeating the same request leaves one entry. |
| DELETE | `/api/v1/meal-planner/{date}/` | Optional `meal` query parameter: `breakfast`, `lunch` or `dinner` (default) | Clear that meal of the date. Returns 204, including when it is already empty. |
| POST | `/api/v1/meal-planner/add-to-list/` | `week` and exactly one of `shopping_list_id` or `title` | Copy the week's ingredients to an existing owned list or a new list, returning the list and its items. |

`date` and `week` use ISO calendar dates. Any day in a week selects the Monday on or before it. Each day of a week read has `meals` with `breakfast`, `lunch` and `dinner`: a recipe summary with `id` and `title`, or `null` for an empty meal. The day's `recipe` repeats the dinner, so clients written before a day had three meals keep working. Empty days are included. A PUT returns the date, the meal, and its recipe summary. Full recipe details are available from `/api/v1/recipes/{id}/`.

For example, `GET /api/v1/meal-planner/?week=2027-01-01` returns:

```json
{
  "week_start": "2026-12-28",
  "week_end": "2027-01-03",
  "days": [
    {"date": "2026-12-28", "recipe": null, "meals": {"breakfast": null, "lunch": null, "dinner": null}},
    {"date": "2026-12-29", "recipe": null, "meals": {"breakfast": null, "lunch": null, "dinner": null}},
    {"date": "2026-12-30", "recipe": null, "meals": {"breakfast": null, "lunch": null, "dinner": null}},
    {"date": "2026-12-31", "recipe": null, "meals": {"breakfast": null, "lunch": null, "dinner": null}},
    {
      "date": "2027-01-01",
      "recipe": {"id": 12, "title": "Soup"},
      "meals": {"breakfast": {"id": 7, "title": "Porridge"}, "lunch": null, "dinner": {"id": 12, "title": "Soup"}}
    },
    {"date": "2027-01-02", "recipe": null, "meals": {"breakfast": null, "lunch": null, "dinner": null}},
    {"date": "2027-01-03", "recipe": null, "meals": {"breakfast": null, "lunch": null, "dinner": null}}
  ]
}
```

To create a shopping list, send `{"week": "2027-01-01", "title": "Weekly shop"}`. To use an existing list, send `{"week": "2027-01-01", "shopping_list_id": 8}`. Supplying both targets or neither is a validation error. A week with no planned recipes is rejected without creating a list.

Matching ingredients and compatible quantities are merged using the existing shopping-list rules. Every planned meal contributes, except meals the user switched off in the settings of the web app (reading a week still returns all three meals); a recipe planned for several meals contributes once per meal. **Repeating the POST adds the ingredients again**; this operation is not idempotent. Copying never clears the plan. Validation failures return 400; all data stays scoped to the token owner.
