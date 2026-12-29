# 0012. Native app: headless sign-in, device tokens and sync over the REST API

**Status:** Accepted, 2026-12-17. Supersedes the "one token per user" part of
[0005](0005-personal-api-token.md) for app devices. The "Idempotency keys" part is superseded by
[0016](0016-idempotency-in-one-transaction-and-owner-lock.md). That changing the password does not sign devices out is
superseded by [0020](0020-a-new-password-ends-every-other-access.md). That only the feed and the next write remove
expired data is superseded by [0026](0026-expired-sync-data-is-deleted-every-night.md).

## Context

Mampio gets a native iPhone app (SwiftUI, iOS 26+, in its own repository); an Android app may follow. The app keeps
shopping lists usable without a network: it changes them offline, queues the writes, and syncs when it is online
again. It signs in natively with email and password, Apple, Google, or a passkey.

Until now a user had at most one API token ([0005](0005-personal-api-token.md)); signing in on a phone would have
replaced the token of the user's assistants. The API returned whole collections, hard deletes left no trace, and a
retried `POST` after a lost response added an item twice.

## Decision

- **Sign-in through allauth's headless API**, app client only (`HEADLESS_CLIENTS = ("app",)`, `/_allauth/app/v1/`):
  the same accounts, adapter and rules as the web (passkeys sign in on their own, [0011](0011-passkeys.md); Apple
  relay addresses, [0010](0010-sign-in-with-apple.md)). Native Apple and Google sign-in hand the provider's ID token
  to allauth, which checks it against a hidden second provider app with the app's client ID (`APPLE_APP_CLIENT_ID`,
  `GOOGLE_APP_CLIENT_ID`, [`settings/base.py`](https://github.com/diefenbach/mampio/blob/main/src/project/settings/base.py)).
  `/.well-known/apple-app-site-association` names the app, so it may use the site's passkeys.
- **One access token per device.** A token strategy
  ([`accounts/tokens.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/tokens.py)) gives every
  completed sign-in a `DeviceToken` (prefix `mpa_`, stored only as a SHA-256 hash, no expiry), which the REST API
  accepts as `Authorization: Bearer` next to the personal token
  ([`authentication.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/authentication.py)). The device
  revokes it on sign-out (`DELETE /api/v1/auth/token/`), the user can sign out any device in the settings, and
  deleting the account removes all. The personal token of
  0005 stays as it is, one per user, for assistants.
- **Change feed with tombstones.** `GET /api/v1/sync/changes/?since=<cursor>` returns every record changed since the
  cursor and the deletions since then ([`services.sync_changes`](https://github.com/diefenbach/mampio/blob/main/src/mampio/services.py)).
  The cursor is the server time of the previous response; the query reaches one minute further back
  (`SYNC_OVERLAP`), so a write whose transaction committed after the previous read is not lost, at the price of
  sending some records twice. Every synced model has `updated_at`; bulk updates (positions, department removal)
  set it too, and a change to an ingredient or step changes its recipe. Deletions leave a `Tombstone`, written by
  `post_delete` signals so the web, API, MCP, admin and cascades all record them, except when a whole account is
  deleted. Tombstones are kept 90 days and removed by the feed itself; an older cursor answers 410 and the app
  syncs everything again.
- **Idempotency keys.** A write with an `Idempotency-Key` header is carried out once per user and key; its response
  is stored 30 days and replayed for a retry with the same method, path and body
  ([`api/idempotency.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/api/idempotency.py)). Server
  errors are not stored.
- **Conflict rule: field-wise last write wins, deleting wins.** The server keeps no versions. `PATCH` writes only the
  fields it names, in the order the requests arrive; a write to a deleted record answers 404.
- **Account deletion through the API** (`POST /api/v1/account/delete/`, App Store guideline 5.1.1(v)) with the
  same confirmation and the same service as the web.

The protocol is documented for app developers in [`docs/sync.md`](../sync.md).

## Alternatives considered

- **allauth's session token on the REST API** (`XSessionTokenAuthentication`): no new model, but the session
  expires after two weeks without a save, which signs out an app that was offline for a while.
- **allauth's JWT strategy:** short-lived access tokens with refresh, but a new signing key to keep and rotate, and
  refresh needs a live session too.
- **Several personal tokens per user (changing 0005):** the settings page and MCP would have to handle many
  tokens; app tokens appear and go with sign-ins, without the user copying anything.
- **A change log table or a database sequence as cursor:** exact, but every write path would have to append to it;
  timestamps plus an overlap reuse `updated_at`, which most models already had.
- **Soft deletes (`deleted_at` on every model):** every query in the web, API and MCP would have to filter them out.
- **Client UUIDs as IDs:** natural for offline creation, but every model, URL and MCP tool would change; the queue
  maps local IDs to server IDs after each `POST`, which idempotency keys make safe.
- **Conditional updates (`If-Match` with a version):** catches every conflict, but each one needs a merge in the
  app; for a shopping list, field-wise last-write-wins is what users expect.
- **A batch endpoint for queued writes:** fewer requests, but a second way to write everything. The queue sends
  writes one by one; the rate limit of 120 per minute is enough for a shopping trip.

## Consequences

- Good: assistants and any number of devices are signed in side by side; a lost phone is cut off by signing out
  there or by deleting the account.
- Good: syncing costs one request for the changes plus one per queued write, and retries are safe.
- Bad: device tokens do not expire. A lost device stays signed in until the user signs it out under Settings →
  Sign-in → Signed-in apps, or deletes the account; changing the password does not sign devices out.
- Bad: two writes to the same field from different devices: the one that arrives last wins, even if it was made
  earlier offline.
- Bad: no paging in the feed; the first sync of a large account is one big response.
- Bad: one more table that grows with every deletion (tombstones, 90 days) and one with every keyed write
  (idempotency records, 30 days); both are pruned per user when that user syncs or writes again.
- Bad: Mampio relies on allauth's headless API and token strategy (allauth is pinned below 66), and on a quirk:
  a passkey sign-in builds its response twice, so the strategy issues the token once per request.
