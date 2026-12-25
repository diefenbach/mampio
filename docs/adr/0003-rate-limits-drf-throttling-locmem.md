# 0003. Rate limits with DRF throttling and LocMemCache

**Status:** Accepted, 2026-12-16 ([#131](https://github.com/diefenbach/mampio/pull/131))

## Context

Before the public launch, no single account or anonymous client should be able to flood the REST API or the MCP
server. Mampio runs behind one nginx proxy, with one gunicorn worker for the web app and a separate MCP process.

## Decision

We use Django REST framework's throttling, set globally in
[`REST_FRAMEWORK`](https://github.com/diefenbach/mampio/blob/main/src/project/settings/base.py): per user 120 requests a minute (`burst`) and 5000 a day
(`sustained`), and 30 a minute per client IP for anonymous requests. Over a limit the API answers 429 with
`Retry-After`. The MCP server runs the same throttle classes after resolving the token's user
([`mampio/mcp_server.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/mcp_server.py), [`mampio/api/throttling.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/api/throttling.py)),
so the rule exists once. `TRUSTED_PROXY_COUNT = 1` makes DRF and allauth take the client IP from the last
`X-Forwarded-For` entry, which nginx writes. Counts live in Django's default cache, a `LocMemCache`; no
`CACHES` setting and no new service.

## Alternatives considered

- **Redis or another shared cache:** exact counts across processes and restarts, but one more service to run.
- **Limits in nginx:** cannot tell users apart by token and does not cover the MCP tool errors.

## Consequences

- Good: no new dependency or environment variable; one rule for API and MCP; allauth's sign-in limits now key on
  the real client IP instead of the proxy's.
- Bad: counts are per process: the API and the MCP server count separately, so a user can use up to twice the
  budget. A restart (every deploy) resets the counts.
- Bad: the web UI (session views) is not throttled.
- Move the counts to a shared cache such as Redis when the app runs more than one worker or host, or when the
  limits must hold across restarts. With another proxy in front (a CDN), raise `TRUSTED_PROXY_COUNT`.
