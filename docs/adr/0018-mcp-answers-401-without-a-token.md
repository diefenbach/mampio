# 0018. The MCP server answers 401 without a token

**Status:** Accepted, 2026-12-26. Adds to [0005](0005-personal-api-token.md), which stays in force.

## Context

Until now only the tools checked the token. `initialize` and `tools/list` answered everyone, and a missing or wrong
token was a tool error inside a `200`. When a user adds Mampio as a custom connector, Claude therefore preselects "No
sign-in", and a connector saved that way fails at the first tool call.

What the documentation says:

- The [MCP specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization) makes
  authorization optional, but requires 401 for invalid tokens. Servers that follow its authorization section must
  implement OAuth, with protected resource metadata (RFC 9728) that names an authorization server.
- [Claude's connector documentation](https://claude.com/docs/connectors/building/authentication) supports a fixed key in
  a request header, ignores `WWW-Authenticate` on a `200`, and looks for OAuth through `resource_metadata` in the 401
  and then under `/.well-known/`. It does not say which answer makes the dialog preselect "API key".

## Decision

`RequireToken` in [`mcp_server.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/mcp_server.py) checks the token of every HTTP request to `/mcp` before the
MCP SDK sees it. Without a valid token it answers `401` with `WWW-Authenticate: Bearer`, as the REST API does. Mampio
announces no OAuth: no `resource_metadata`, and 404 for the metadata addresses. Requests with a valid token are handled as
before.

## Alternatives considered

- **Metadata without an authorization server:** RFC 9728 allows it, the MCP specification does not, and clients would
  take it as a sign of OAuth.
- **The SDK's own token check (`token_verifier`):** needs the address of an OAuth issuer, which Mampio does not have.
- **401 only for tool calls, open `initialize` and `tools/list`:** Claude's pattern for optional OAuth sign-in; the
  server would still look open when it is added.
- **OAuth:** the best experience for users, but still the larger step described in 0005.

## Consequences

- Good: a wrong or missing token shows up when connecting, not at the first tool call, and strangers can no longer read
  the tool list or hold event streams open.
- Bad: one more token query per request.
- Bad: clients that try OAuth after any 401 fail with a message about signing in when the token is wrong. There are
  [reports](https://github.com/anthropics/claude-ai-mcp/issues/644) of Claude doing this even with a key configured.
- Bad: clients can no longer read the server's name before the token is entered, so the name may have to be typed.
- Open: whether Claude now preselects "API key" can only be seen by adding the connector again after the deploy.
