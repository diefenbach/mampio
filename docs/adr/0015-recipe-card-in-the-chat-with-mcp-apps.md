# 0015. Show recipes as a card in the chat with MCP Apps

**Status:** Accepted, 2026-12-23.

## Context

`get_recipe` and `generate_recipe_image` return the recipe as JSON and its picture as an image block. The assistant sees
both, but the user often gets only a retelling, without the picture and without a way into Mampio.
[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview) is an extension of MCP: a tool names an HTML page
that the client draws in a sandboxed frame in the chat. Claude supports it on the web, on the desktop and in the phone
apps.

## Decision

Both tools link to one card, `ui://mampio/recipe-card.html`, registered through the `Apps` extension of the MCP SDK that
Mampio already uses ([`mcp_server.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/mcp_server.py)).

- **One static page:** [`mcp_recipe_card.html`](https://github.com/diefenbach/mampio/blob/main/src/mampio/mcp_recipe_card.html) holds its
  CSS and JavaScript, speaks the small part of the protocol it needs itself, and contains no user data. It reads the
  existing tool result, which stays unchanged for every client.
- **The picture is embedded:** the card shows the image block of the result as a `data:` URL. That needs no request from
  the user's device and works with the strictest content policy. The documentation of Claude does not say that every
  client passes image blocks on, so the card falls back to `picture_url`; `https://app.mampio.com` is the only domain
  its policy allows.
- **Smaller chat pictures:** at most 600 px at WebP quality 80 (before: 800 px, 85). Claude takes results above about
  150,000 characters out of the chat, and the card would stay empty. The largest of the 39 pictures in production on
  2026-12-23 comes to about 91,000 characters.
- **Fixed address:** `https://app.mampio.com` is written into the card and its policy. There is one installation, and a
  setting would have no second value today.
- **Two languages in the page:** German or English by the locale the client reports. The client loads the page without
  the user's token, so `django.po` and the user's language are out of reach.

## Alternatives considered

- **Text and image only, as before:** no code, but the look of a recipe is left to each assistant.
- **Load the picture from `picture_url` only:** smaller results, but every view needs a request from the device to Mampio,
  and the assistant needs the image block anyway.
- **The JavaScript SDK `@modelcontextprotocol/ext-apps`:** handles the whole protocol, but adds a bundle of several
  hundred kilobytes or a CDN to a page of ten.
- **`structuredContent` for the card:** the way the documentation suggests, but some clients then show the model that
  instead of the text, so the result would change for clients without cards.

## Consequences

- Good: the user sees the recipe with its picture in the chat and is one tap away from Mampio.
- Good: no new dependency, and nothing changes for clients without support.
- Bad: the protocol code in the page is ours to maintain when MCP Apps changes.
- Bad: a local or second installation shows links to production until the address becomes a setting.
- Bad: an exceptionally detailed picture can still exceed the limit; the card then shows a short message and the button.
- The card has a browser test with a minimal host page (`e2e/test_mcp_recipe_card.py`). The official example host was used
  by hand only: it must be built from another repository with npm, which is too slow and fragile for the suite. The real
  Claude apps can be checked only after a deploy.
