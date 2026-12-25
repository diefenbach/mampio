# 0014. Users generate recipe pictures with Google's Gemini

**Status:** Accepted, 2026-12-23. Supersedes the part of [0008](0008-recipe-images-on-media-volume.md) that kept
generation an operator command.

## Context

Recipes that an assistant creates usually have no picture, and assistants fall back to photos from the web that the
user has no rights to. Record 0008 left generation to the operator, because each picture costs money and users could
abuse it.

## Decision

Users generate a picture with a button on the recipe's page or through the MCP tool `generate_recipe_image`. Both call
[`services.generate_recipe_image`](https://github.com/diefenbach/mampio/blob/main/src/mampio/services.py), which asks `gemini-3.1-flash-image`
over plain HTTPS ([`image_generation.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/image_generation.py)), without a new
dependency.

- **Cost:** at most 3 pictures per user and 50 in total per calendar day, counted in the table `GeneratedPicture`, so
  the limits hold across the web workers, the MCP server and restarts. A failed attempt does not count.
  *Note, 2026-12-23:* 3 is now the default of `User.generated_pictures_per_day`, which the operator changes per user in
  the Django admin; the total stays a constant.
- **Privacy:** only the recipe's title and ingredient names are sent, nothing about the user. The key belongs to the
  paid tier, where Google does not use inputs for training.
- **Key:** `GEMINI_API_KEY` exists only on the server, from a Google project used for Mampio alone, so cost, quota and
  a leaked key stay contained. Without it the feature is hidden.
- **Misuse:** users write the title and the ingredient names. The prompt cuts them, marks them as data between tags and
  puts the fixed rules (food and tableware only, no people, text or brands) last. Gemini's adjustable safety filters,
  off by default, are set to `BLOCK_LOW_AND_ABOVE`.
- **Honesty:** `Recipe.image_ai_generated` marks these pictures wherever the web app shows them large, and is reset when
  the picture is replaced or removed. A picture of the user's own is never replaced by a generated one.

## Alternatives considered

- **The assistant generates the picture and uploads it (`set_recipe_image`):** no cost for Mampio, but most assistants
  cannot create images or hand over the file.
- **The throttles of [0003](0003-rate-limits-drf-throttling-locmem.md) for the limits:** they count per process and
  forget on every deploy, which is too loose where each call costs money.
- **A background job:** keeps web workers free, but needs a queue and a worker process for a call that takes about ten
  seconds.

## Consequences

- Good: a recipe gets a fitting picture in one step, with a known upper limit on cost.
- Bad: one more external service that receives user content; the privacy policy must name it.
- Bad: a generation occupies one gunicorn worker for its duration, about ten seconds and at most about 25
  (`TIMEOUT`, below gunicorn's 30). If pictures are generated often, move to threads or a background job.
- Bad: parallel requests of different users can exceed the total limit by a few pictures.
- REST has no route for it yet; the native app would need one, and the AI mark in the recipe data.
