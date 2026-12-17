# 0005. Personal API token for the REST API and MCP

**Status:** Accepted, 2026-12-16 ([#132](https://github.com/diefenbach/mampio/pull/132)). Partly superseded by
[0012](0012-native-app-sync-and-device-tokens.md): app devices get their own access tokens; the one personal token
per user stays.

## Context

The REST API and the MCP server let scripts and AI assistants (Claude, ChatGPT, Codex) read and change a user's
lists and recipes. Each request must identify the user without a browser session.

## Decision

Both accept one personal DRF token per user as `Authorization: Bearer <token>`
([`mampio/authentication.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/authentication.py), `user_from_authorization` in
[`mampio/mcp_server.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/mcp_server.py)). Users create, replace and delete their token themselves on
the settings page; the logic is in [`services.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/services.py) (`create_api_token`,
`revoke_api_token`). The settings page and the Help page show per assistant how to connect with the token. OAuth
is not built for now; connecting assistants without a token is on the public
[roadmap](https://mampio.com/roadmap.html) under "Next".

## Alternatives considered

- **OAuth 2.1 authorisation server:** the standard way for MCP clients and ChatGPT to connect without copying a
  secret, with scopes and per-client revocation, but much more code and attack surface than the launch needs.
- **Session cookies only:** do not work for scripts or remote assistants.

## Consequences

- Good: small, well-tested code (DRF's `TokenAuthentication`); the same token works for the API, MCP and the
  ChatGPT action schema.
- Bad: users copy a long-lived secret into each assistant; it has full access to the account, with no scopes and
  no per-client revocation (replacing the token cuts off every client at once).
- Bad: assistants that expect OAuth need a workaround (Claude Desktop through `mcp-remote`).
- Adding OAuth for easier assistant connection needs a new ADR that supersedes this one.
