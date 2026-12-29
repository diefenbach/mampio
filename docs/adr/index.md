# Architecture decision records

An architecture decision record (ADR) states one decision that shapes Mampio: its context, what was decided, the
alternatives, and the consequences, good and bad. Each record is short and links to the code or pull request that
implements it. See [0001](0001-record-architecture-decisions.md) for how records are written and changed.

```{toctree}
:maxdepth: 1

0001-record-architecture-decisions
0002-django-first-server-rendered-htmx
0003-rate-limits-drf-throttling-locmem
0004-error-tracking-sentry-eu
0005-personal-api-token
0006-public-recipe-share-token
0007-shared-business-operations-in-services
0008-recipe-images-on-media-volume
0009-editor-actions-side-bar-and-change-state
0010-sign-in-with-apple
0011-passkeys
0012-native-app-sync-and-device-tokens
0013-browser-tests-only-locally-for-now
0014-generated-recipe-pictures-with-gemini
0015-recipe-card-in-the-chat-with-mcp-apps
0016-idempotency-in-one-transaction-and-owner-lock
0017-one-email-address-per-account
0018-mcp-answers-401-without-a-token
0019-limits-on-expensive-work
0020-a-new-password-ends-every-other-access
0021-sentry-reports-are-scrubbed
0022-api-token-stored-as-a-hash
0023-apple-tokens-are-revoked-on-account-deletion
0024-one-large-read-at-a-time
0025-no-names-from-google-and-apple
0026-expired-sync-data-is-deleted-every-night
```
