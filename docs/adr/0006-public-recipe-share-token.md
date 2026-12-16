# 0006. Public recipe sharing by a random share token

**Status:** Accepted, 2026-12-16 ([#129](https://github.com/diefenbach/mampio/pull/129))

## Context

All data is scoped to the signed-in user. Users want to send a recipe to people without an account. A public page
must not open a way to guess other recipes or learn anything about their owner.

## Decision

A recipe gets a public read-only page at `/r/<share_token>/` only when its owner shares it. The token is random
(`secrets.token_urlsafe(16)`) and stored in the unique, nullable field `Recipe.share_token`
([`models.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/models.py)); `share_recipe` and `unshare_recipe` in
[`services.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/services.py) set and clear it. [`RecipePublicView`](https://github.com/diefenbach/mampio/blob/main/src/mampio/recipe_views.py)
looks the recipe up by token only, never by ID, shows that recipe alone with nothing about the owner, and answers
404 for unknown tokens and once sharing stops. [`AGENTS.md`](https://github.com/diefenbach/mampio/blob/main/AGENTS.md) names this as one of two exceptions to
per-user scoping.

## Alternatives considered

- **Public URL by recipe ID:** IDs can be enumerated.
- **Signed URLs (Django's signing):** cannot be revoked one by one without storing state anyway.
- **Sharing only to other Mampio accounts:** needs an account on the other side.

## Consequences

- Good: links cannot be guessed; stopping sharing revokes the link at once; sharing again creates a new token.
- Good: the page is `noindex` and loads no third-party scripts.
- Bad: anyone with the link can read the recipe; there is no expiry and no access log.
- Bad: sharing is web-only; the API and MCP cannot share or stop sharing.
