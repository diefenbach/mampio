# 0002. Django-first with server-rendered templates and HTMX

**Status:** Accepted, 2026-10-30 (first commit, `AGENTS.md`)

## Context

Mampio is a small shopping-list and recipe app maintained by one person. It needs forms, lists and a few live
updates (checking items, reordering, live search), and it must stay cheap to change and to test.

## Decision

Mampio is Django-first: Django forms, templates and class-based views render the pages on the server. HTMX does
partial page updates; a fragment that one page renders on its own is a `{% partialdef %}` in that page. SortableJS
is used only for ordering items. Browser JavaScript stays small. There is no SPA and no PWA. See the conventions in
[`AGENTS.md`](https://github.com/diefenbach/mampio/blob/main/AGENTS.md) and the pinned vendor files in [`package.json`](https://github.com/diefenbach/mampio/blob/main/package.json).

## Alternatives considered

- **SPA (React, Vue) with a JSON API:** a second application, build chain and state layer for little gain.
- **PWA with offline support:** offline sync of lists would need conflict handling that the app does not need now.
- **Plain full-page reloads only:** simpler still, but checking items and reordering would feel slow.

## Consequences

- Good: one language and one test stack (pytest, Playwright through pytest-playwright); pages work without a build
  step; Django's CSRF, forms and translations apply everywhere.
- Good: the REST API and MCP server reuse the same services instead of feeding a client app.
- Bad: no offline use; HTMX requests outside a form must send the CSRF token explicitly.
- Bad: richer interactions need care to stay within small JavaScript modules.
