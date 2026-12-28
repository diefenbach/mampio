# App sync protocol

This page is the contract between the server and native apps (the iPhone app first, Android later). It covers
sign-in, the tokens a device uses, reading changes since the last sync, sending offline writes safely, the conflict
rule and the error codes. Everything else about the REST API (record shapes, validation, the individual
endpoints) is in {doc}`api`. The decisions behind this page are recorded in ADR 0012.

All paths are relative to the site, `https://app.mampio.com` in production. All bodies are JSON
(`Content-Type: application/json`), all times are ISO 8601 with a UTC offset, all IDs are integers assigned by the
server.

## Overview

1. The app signs in through django-allauth's headless API for apps (`/_allauth/app/v1/`) and receives a
   **session token** and an **access token**.
2. It calls the REST API (`/api/v1/`) with `Authorization: Bearer <access token>`. Every device has its own access
   token; the personal API token for assistants (Settings → API & assistants) is not touched.
3. It reads everything once with `GET /api/v1/sync/changes/`, then only what changed with
   `GET /api/v1/sync/changes/?since=<cursor>`.
4. Changes made offline go into a local queue. Each queued write carries an `Idempotency-Key` and is sent with the
   ordinary REST endpoints, one after another, oldest first. Then the app reads the changes again.

## Sign-in

The headless API is django-allauth's own; its full reference is served by allauth (see "Headless API" in the
allauth documentation, version 65.x). Mampio uses the **app** client: every request to `/_allauth/app/v1/` after the
first sign-in step sends the session token in the `X-Session-Token` header. Cookies are not used.

A successful sign-in answers HTTP 200 with the signed-in user and, in `meta`, both tokens:

```json
{
  "status": 200,
  "data": {"user": {"id": 42, "email": "anna@example.com", "has_usable_password": true, "...": "..."},
           "methods": [{"method": "password", "at": 1797500000.0, "email": "anna@example.com"}]},
  "meta": {"is_authenticated": true,
           "session_token": "wq9n3l1k0x4c3v8b7n6m5a2s1d0f9g8h",
           "access_token": "mpa_0b7x...43 characters..."}
}
```

- **`session_token`** identifies the allauth session. The app needs it only for allauth endpoints (signing out,
  managing passkeys and changing the email address). It expires like a web session (two weeks without use); an expired session
  does not sign the device out of the REST API.
- **`access_token`** is the device's token for `/api/v1/`. It starts with `mpa_`, does not expire, and stays valid
  until the app revokes it (`DELETE /api/v1/auth/token/`), the user signs the device out on the web (Settings →
  Sign-in → Signed-in apps), the account gets a new password, or it is deleted. A revoked token answers 401. Store it
  in the Keychain. A new sign-in on the same device creates a new access token; revoke the old one first.
- Send the optional header `X-Device-Name` (at most 100 characters, for example "Anna's iPhone") with the request
  that completes the sign-in; it names the access token so the user can recognise the device.

When a sign-in cannot finish yet (for example the email address is not confirmed), allauth answers HTTP 401 with
`data.flows` listing what is pending, or 400 with `errors`. Its responses follow allauth's format, not the
`{"code": ...}` format of `/api/v1/`.

### Email and password

```text
POST /_allauth/app/v1/auth/login
X-Device-Name: Anna's iPhone

{"email": "anna@example.com", "password": "correct horse battery staple"}
```

Sign-up is `POST /_allauth/app/v1/auth/signup` with `{"email": ..., "password": ..., "at_least_18": true}`. The app
must ask the user to confirm that they are at least 18 years old and send `at_least_18` only from that answer; without
it the server answers 400 with an error for `at_least_18` and creates no account. Email confirmation is mandatory
and works by link, as on the web: the email links to the web page that confirms the address. Until then the sign-up
answers 401 with the pending flow `verify_email`; after confirming in the browser the user signs in in
the app with email and password. Password reset: `POST /_allauth/app/v1/auth/password/request` with `{"email": ...}`;
the link opens the web page that sets the new password. A new password, set on the web or in
the app, ends the access tokens of all devices and their allauth sessions; a change made in the app answers with a new
`session_token` for this device, which then signs in again for a new access token. A reset also
removes the account's passkeys and connected Google and Apple accounts.

### Sign in with Apple and Google (native)

The app signs in with the native SDK (`ASAuthorizationAppleIDProvider`, Google Sign-In) and hands the ID token to the
server:

```text
POST /_allauth/app/v1/auth/provider/token
X-Device-Name: Anna's iPhone

{"provider": "apple", "process": "login",
 "token": {"client_id": "com.mampio.app", "id_token": "<identityToken from Apple>"}}
```

For Google, `provider` is `"google"`, `client_id` is the iOS OAuth client ID, and `id_token` is the ID token from
Google Sign-In. `client_id` must be the app's own client ID that the server is configured for (`APPLE_APP_CLIENT_ID`,
`GOOGLE_APP_CLIENT_ID`, see {doc}`installation`); any other value is rejected. The same email rules as on the web
apply: a verified address of an existing account signs in to that account; any other address, such as an Apple *Hide My
Email* address, needs a new account.

For a new account the answer is 401 with the pending flow `provider_signup`, and no account exists yet. Ask the user to
confirm their age, then finish with the session token from `meta.session_token` of that answer. The response completes
the sign-in, so send `X-Device-Name` here too:

```text
POST /_allauth/app/v1/auth/provider/signup
X-Session-Token: <session token from the 401 answer>
X-Device-Name: Anna's iPhone

{"email": "<address from the ID token>", "at_least_18": true}
```

Mampio does not store the user's name: do not ask Apple for it (`requestedScopes` without `.fullName`), and do not
send it; the server ignores a `user` field in these requests.

### Passkeys

Passkeys sign in on their own, as on the web (ADR 0011). The relying party ID is `app.mampio.com`.

1. `GET /_allauth/app/v1/auth/webauthn/login` returns `data.request_options` (WebAuthn `PublicKeyCredentialRequestOptions`
   as JSON) and a session token in `meta.session_token`.
2. The app asks the system for an assertion and posts it with that session token:

```text
POST /_allauth/app/v1/auth/webauthn/login
X-Session-Token: <session token from step 1>
X-Device-Name: Anna's iPhone

{"credential": {"id": "...", "rawId": "...", "type": "public-key",
                "response": {"clientDataJSON": "...", "authenticatorData": "...", "signature": "...", "userHandle": "..."}}}
```

Adding a passkey from the app (`/_allauth/app/v1/account/authenticators/webauthn`) needs a recent sign-in, as on the
web. Passkey sign-up is not offered: create the account first. Changing email addresses and connecting Google or
Apple need the same: later than five minutes after signing in, allauth answers 401 with the flow `reauthenticate`
(`POST /_allauth/app/v1/auth/reauthenticate` with `{"password": ...}`) or `reauthenticate_by_code`.

### Signing out

1. `DELETE /api/v1/auth/token/` with the access token revokes it (HTTP 204).
2. `DELETE /_allauth/app/v1/auth/session` with the session token ends the allauth session (allauth answers 401,
   which means "signed out").

### Deleting the account

```text
POST /api/v1/account/delete/
Authorization: Bearer mpa_...

{"confirmation": "<current password, or the account's email address when it has no password>",
 "apple_authorization_code": "<optional, see below>"}
```

HTTP 204 deletes the account and everything in it, exactly like Settings → Delete account on the web, and every token
of the account stops working. A wrong confirmation answers 400 with `code` `invalid_input` and deletes nothing.
An account without a password whose address ends in `@privaterelay.appleid.com` (Apple's *Hide My Email*) can also be
confirmed with the word `DELETE` or `LÖSCHEN`: ask for the word, not for the address, which its owner does not know.
Spaces around it and upper or lower case do not matter, and both words count in every language.
What to ask this account for is `delete_confirmation` in the answer of `GET /api/v1/account/` (below): `password` (the
current password), `email` (the account's address) or `word` (`DELETE` or `LÖSCHEN`). Do not work it out in the app.
This endpoint ignores an `Idempotency-Key`: after a lost response, a retry that answers 401 means the account is gone.

**With Sign in with Apple connected**, Apple requires that Mampio's access is revoked too (ADR 0023). The server needs a
fresh authorization code for that:

1. When the user opens the deletion, ask whether Apple is connected. This works with the access token alone; allauth's
   `account/providers` needs the session, which may have expired, and Apple may have been connected on the web. A
   server without this endpoint answers 404; then delete without a code.

   ```text
   GET /api/v1/account/
   Authorization: Bearer mpa_...

   {"apple_connected": true, "delete_confirmation": "word"}
   ```

2. If so, after the user confirmed, run `ASAuthorizationAppleIDProvider().createRequest()` without requested scopes and send
   the credential's `authorizationCode`, decoded as UTF-8, as `apple_authorization_code`. The user must choose the
   connected Apple Account: a code of another one revokes nothing.
3. If the user cancels Apple's dialog or it fails, delete without the field, and tell them that they can remove Mampio
   in the settings of their [Apple Account](https://support.apple.com/en-us/102571).

A code is valid for five minutes and only once. A wrong confirmation (400) does not use it up. The answer is 204 also when
Apple refuses or cannot be reached. The server asks Apple before it answers, so wait at least 30 seconds.

## Reading changes

```text
GET /api/v1/sync/changes/
GET /api/v1/sync/changes/?since=<cursor>
Authorization: Bearer mpa_...
```

Without `since`, the response contains every record of the user and `"full": true`: the app replaces its local copy
(keeping queued writes that were not sent yet). With `since`, it contains every record that changed since that cursor
and the deletions since then, and `"full": false`.

```json
{
  "cursor": "2026-12-17T21:04:05.123456+00:00",
  "full": false,
  "shopping_lists": [
    {"id": 12, "title": "Saturday", "icon": "basket", "date": "2026-12-19", "position": 1,
     "created_at": "2026-12-17T20:00:00+00:00", "updated_at": "2026-12-17T21:03:59.512000+00:00"}
  ],
  "shopping_items": [
    {"id": 301, "list_id": 12, "name": "Milk", "quantity": "1 l", "department": "dairy", "checked": true,
     "position": 2, "created_at": "2026-12-17T20:00:00+00:00", "updated_at": "2026-12-17T21:04:01.000000+00:00"}
  ],
  "departments": [
    {"id": 3, "code": "dairy", "name": "Dairy", "label": "Dairy", "position": 4,
     "updated_at": "2026-12-17T08:00:00+00:00"}
  ],
  "articles": [
    {"id": 77, "name": "Milk", "department": "dairy", "updated_at": "2026-12-17T21:04:01.000000+00:00"}
  ],
  "recipes": [
    {"id": 5, "title": "Pancakes", "description": "", "is_favorite": true,
     "picture_url": "https://app.mampio.com/media/recipes/5.webp", "image_ai_generated": true,
     "calories": null, "protein": null, "carbohydrates": null, "fiber": null, "fat": null,
     "preparation_minutes": 20, "servings": 2, "position": 1,
     "created_at": "2026-12-01T10:00:00+00:00", "updated_at": "2026-12-17T19:00:00+00:00",
     "ingredients": [{"id": 9, "name": "Flour", "quantity": "200 g", "position": 1}],
     "steps": [{"id": 4, "text": "Mix the flour with the milk.", "position": 1,
                "ingredients": [{"index": 0, "quantity": "200 g", "partly": false}]}]}
  ],
  "meal_plan_entries": [
    {"id": 8, "date": "2026-12-19", "meal": "dinner", "recipe_id": 5, "updated_at": "2026-12-17T18:00:00+00:00"}
  ],
  "deleted": [
    {"type": "shopping_item", "id": 299, "deleted_at": "2026-12-17T21:02:00.000000+00:00"}
  ]
}
```

Rules:

- **The cursor is opaque.** Store the `cursor` of the last response and send it back unchanged as `since`. Do not
  build or compare cursors yourself; their format may change.
- **Records are whole.** Each record has all its fields; replace the local copy. A recipe always comes with all its
  ingredients and steps: a change to one ingredient or step changes the recipe. Shopping lists come without their
  items; items are their own records and name their list in `list_id`.
- **Steps name their ingredients.** Each step's `ingredients` lists what the step needs, as the web cooking mode
  shows it: `index` is the 0-based position in the recipe's own `ingredients`, in the order of the response (look the
  name up there); `quantity` is ready to show and may be `""`; `partly` is true when the step gives no quantity and
  other steps use the ingredient too. `quantity` is then the ingredient's full quantity, to show as "of 3 EL" after the
  name, or `""` when that has no number ("nach Geschmack"): show only the name. `[]` means that the step names none. The server works this out from the texts:
  do not do it in the app, and never send the field. Where a step uses the rest of an ingredient, `quantity` is a word in
  the language of the request (`remaining`, `Rest`).
- **Records may repeat.** The server returns a little more than strictly needed (everything changed in the minute
  before the cursor) so that no change is ever missed. Applying a record twice must do no harm; compare
  `updated_at` and keep the newer copy.
- **`deleted` lists tombstones.** `type` is one of `shopping_list`, `shopping_item`, `department`, `article`,
  `recipe`, `meal_plan_entry`; `id` is the deleted record's ID. Remove the local record if present; a tombstone for
  an unknown ID is not an error. Deleting a list also lists each of its items; deleting a recipe also lists its meal
  plan entries. Apply `deleted` after the records.
- **Department references are codes.** Items and articles name their department by its stable `code` (`""` for none).
  A department's `label` is its name translated into the request's language (`Accept-Language`); `position` is the
  user's order of departments, which the list groups its items by.
- **Meal plan entries** hold one recipe for one meal (`breakfast`, `lunch`, `dinner`) of a date; `recipe_id` may be
  `null`.
- **Pictures are URLs.** `picture_url` is absolute or `""`. Download pictures only for the recipes the app keeps
  offline (favourites, recently opened); a changed `updated_at` may mean a changed picture.
- **AI-generated pictures are marked.** `image_ai_generated` is true when `picture_url` is a picture generated by AI, and
  false for any other picture and without one. The app must label such a picture, as the web app does ("AI-generated",
  "KI-generiert"). The server sets the field; never send it. Generating, replacing or removing a picture changes the
  recipe's `updated_at`, so the recipe comes with the next changes.
- There is no paging: one response carries all changes. A first sync of a large account can be a few megabytes.

**Fetching everything again.** The app may drop its cursor at any time and sync without `since`. It has to do that once when
it starts to use a field that it did not store before: a new field does not change `updated_at`, so recipes that are
already on the device do not come again on their own. The same holds for texts in the request's language (a department's
`label`, the word for the rest in a step's `quantity`) after the user changed the language. In a full sync, take every
record of the response, also when its `updated_at` is the same as in the local copy. Count this as done only when the
response has the field: a server that does not send it yet has not said that its value is false or empty.
`image_ai_generated` is such a field: until the app has read it for a recipe, the mark is unknown.

**One large read at a time.** A response with very many recipes, more than about a million characters of steps and
ingredient names, takes the server several seconds. It answers only one such request at a time, for all users
together. While one runs, another gets HTTP 429 with `code` `too_many_requests` and `Retry-After` (10 seconds): keep the
local copy, the queued writes and the cursor, and send the same request again after that time, also when no write is
queued. This can happen to a sync without `since`, to one with an old `since`, and to `GET /api/v1/recipes/`. A
smaller read is never refused for this reason, nor is a sync with a recent `since` that brings few recipes.

**Expired cursors.** Tombstones are kept for **90 days**. A cursor older than that, or one the server cannot read,
answers HTTP 410 with `code` `cursor_expired` (or 400 `invalid_cursor` for a malformed one): sync again without
`since`, which returns `"full": true`. This is the normal case for a device that was away for longer than that: the
server deletes older tombstones every night, for all users, so nothing else would tell the app what is gone.

## Sending changes

The app uses the ordinary REST endpoints of {doc}`api`. The ones the app needs for offline lists:

| Action | Request |
| --- | --- |
| Create a list | `POST /api/v1/shopping-lists/` with `title`, optional `date`, `icon`, `items` |
| Change a list | `PATCH /api/v1/shopping-lists/{id}/` with only the changed fields of `title`, `date`, `icon` |
| Delete a list | `DELETE /api/v1/shopping-lists/{id}/` |
| Add an item | `POST /api/v1/shopping-lists/{id}/add-item/` with `name`, optional `quantity`, `department` |
| Change an item | `PATCH /api/v1/shopping-items/{id}/` with only the changed fields of `name`, `quantity`, `department`, `checked` |
| Delete an item | `DELETE /api/v1/shopping-items/{id}/` |
| Delete checked items | `POST /api/v1/shopping-lists/{id}/delete-completed/` |
| Reorder items | `POST /api/v1/shopping-lists/{id}/reorder/` with all item IDs |
| Favourite a recipe | `POST /api/v1/recipes/{id}/favorite/` with `{"is_favorite": true}` |
| Recipe onto a list | `POST /api/v1/recipes/{id}/add-to-list/` with `list_id` |

### Idempotency keys

Every write the app may retry (`POST`, `PUT`, `PATCH`, `DELETE` under `/api/v1/`) should carry an
`Idempotency-Key` header: a new random UUID per queued write, created when the write is queued and kept for all its
retries. Only deleting the account ignores it.

```text
POST /api/v1/shopping-lists/12/add-item/
Authorization: Bearer mpa_...
Idempotency-Key: 6f1c7a52-3f4e-4a51-9a0e-6d0c1b9e2a11

{"name": "Milk", "quantity": "1 l"}
```

- The first request with a key is carried out and its response (status and body) is stored for **30 days**. After
  that the server deletes the response, at the latest the following night, and forgets the key: the same request would
  be carried out again.
- A repeat with the same key, method, path and body (for a picture upload, `multipart/form-data`: the same size)
  is **not carried out again**: the server answers with the stored
  status and body and the header `Idempotent-Replayed: true`. This makes a retry after a lost response safe, also for
  `add-item`, which would otherwise add the quantity twice.
- The same key with a different method, path or body answers HTTP 422 with `code` `idempotency_key_reused`.
- A repeat that arrives while the first request is still running waits for it and gets its response.
- The write and its response are stored together. If the server fails or is stopped in the middle of a request, either
  both are there and a retry gets the response, or neither is and a retry is carried out. Retry at once with the same
  key. One detail can be missing in such a replay: a recipe picture from `image_url`, which is downloaded after the
  recipe is stored; the changes bring it if it was stored later.
- A response with status 500 or above normally means that nothing was written; retry with the same key.
- A response with status 429 is not stored either; after `Retry-After` seconds, retry with the same key.
- A key is 1 to 255 visible ASCII characters; anything else answers 400 with `code` `invalid_idempotency_key`.
- Keys belong to the user: two users never share a key's response. `GET` ignores the header.

### IDs of records created offline

The server assigns IDs. A list created offline has a local ID until its `POST` succeeds; the queue holds back writes
that refer to it (for example `add-item` on that list) until the response names the server ID, then rewrites them.
`add-item` may answer with an **existing** item when a line with the same name was already on the list (quantities
are merged, see {doc}`api`): replace the local item with the returned one, which may mean merging two local rows.

## Conflict rule

The server keeps no versions; it applies writes in the order they arrive.

- **Field by field, the last write to arrive wins.** `PATCH` changes only the fields it names, so send only the fields
  the user actually changed. Checking an item off on the phone and changing its quantity on the web both survive;
  if both changed the same field, the one that reached the server last wins.
- **Deleting wins.** A write to a record that was deleted answers HTTP 404 with `code` `not_found`. Drop the queued
  write and remove the local record; it also comes as a tombstone in the next changes.
- **Deleting is final and idempotent for the app.** A `DELETE` that answers 404 has the outcome the app wanted; treat
  it as done.
- After the queue is empty, read the changes; the server's records then replace the local copies, which settles any
  difference.

## Errors

`/api/v1/` answers errors as JSON with a stable `code` and a human-readable `detail` (English or German, following
`Accept-Language`), plus field details for validation errors:

| HTTP | `code` | Meaning | What the app does |
| --- | --- | --- | --- |
| 400 | `invalid_input` | The request is invalid (field details in the body) | Drop the write, show the reason |
| 400 | `department_not_found`, `department_ambiguous`, `quantity_overflow`, `selection_mismatch` | See {doc}`api` | Drop the write, show the reason |
| 400 | `invalid_cursor` | `since` is not a cursor | Sync without `since` |
| 400 | `invalid_idempotency_key` | The key is empty, too long or not ASCII | Fix the client |
| 401 | `unauthorized` | No access token, or it was revoked | Sign in again |
| 403 | `forbidden` | Not allowed | Drop the write |
| 404 | `not_found` | The record does not exist or is not the user's (also: was deleted) | Drop the write, remove the record |
| 410 | `cursor_expired` | The cursor is older than 90 days | Sync without `since` |
| 422 | `idempotency_key_reused` | The key was used for another request | Bug in the client; drop the write |
| 429 | — | Rate limit (120 requests per minute, 5,000 per day per user) | Wait `Retry-After` seconds |
| 429 | `too_many_requests` | The server is busy with work of this kind, such as another large read (see "Reading changes"), or a limit on expensive work is reached | Wait `Retry-After` seconds, then send the same request again |
| 5xx | — | Server error | Retry later with the same key |

## Versioning

This contract is version 1. Changes that existing apps can ignore (a new field, a new record type in the changes,
a new error code) are made without notice; apps must ignore unknown fields and unknown `type` values. Anything else
gets a new path.
