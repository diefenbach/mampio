# 0008. Recipe images on the media volume; Gemini generation as an operator command

**Status:** Accepted, the part on Gemini superseded by [0014](0014-generated-recipe-pictures-with-gemini.md), 2026-12-14 ([#104](https://github.com/diefenbach/mampio/pull/104), [#111](https://github.com/diefenbach/mampio/pull/111), [#119](https://github.com/diefenbach/mampio/pull/119))

## Context

Recipes show a picture. Pictures come from uploads, from URLs given in the form, the API, MCP or a JSON import, and
from images an assistant created without a public URL. Loading pictures from foreign servers leaks the reader's IP
and breaks when the source goes away.

## Decision

Mampio stores every picture itself in `Recipe.image` under `MEDIA_ROOT` (`src/media`, served at `/media/`); in
production that folder is the named Docker volume `mampio_media` of the production Compose stack, shared with
nginx. An image URL is downloaded once on save by
[`image_download.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/image_download.py) (SSRF guards, 5 MB, 10 s) and re-encoded as WebP of at most
1600 px; `image_url` is kept only as the source. Uploads through the API and MCP (`set_recipe_image`) take the same
path. The management command
[`generate_recipe_image`](https://github.com/diefenbach/mampio/blob/main/src/mampio/management/commands/generate_recipe_image.py) asks Google's Gemini image
model for a photo and stores it like an upload. It needs `GEMINI_API_KEY` and `--user`; it is run by the operator
and not exposed to users.

## Alternatives considered

- **Hotlinking image URLs:** no storage, but privacy leaks and broken pictures.
- **Object storage (S3):** scales across hosts, but one more service and dependency for a single server.
- **Image generation in the UI:** costs money per image (about 4 US cents) and needs abuse limits.

## Consequences

- Good: pages load images only from Mampio; re-encoding strips metadata and rejects non-images.
- Bad: the media volume must be backed up with the database; it ties the app to one host.
- Bad: nginx must allow request bodies of about 7 MB for uploads.
- Bad: generated pictures need the operator and a billed Google AI Studio key.
