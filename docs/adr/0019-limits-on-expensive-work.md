# 0019. Limits on expensive work and picture slots

**Status:** Accepted, 2026-12-24. Adds to [0003](0003-rate-limits-drf-throttling-locmem.md), which stays in force.

## Context

A security audit showed that one free account could take the site down: a shared recipe with very many ingredients and
steps, an import that downloads hundreds of pictures from slow servers, or a huge picture. Record 0003 limits only
requests to the API and the MCP server, not their cost, and leaves the web UI out. It also assumes one gunicorn worker.
Production runs **three** single-request workers, so three slow requests at a time are enough to block every page, and
the MCP server runs in a container of its own.

## Decision

- **Size:** recipes, lists, imports and whole accounts have upper limits far above normal use, such as 100 ingredients
  and 100 steps per recipe and 200 recipes per import. The numbers live in
  [`validation.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/validation.py) and hold for the web UI, the API and MCP.
- **Rate:** per user 30 imports an hour (adding a planned week to a list counts as one) and 100 pictures an hour; per
  client IP 60 views of shared recipes a minute. They use the throttling of 0003, called from
  [`workload.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/workload.py), so they cover the web UI too.
- **Picture slots:** at most two pictures per container are downloaded, re-encoded after an upload, or generated at the
  same time. The slots are file locks (`flock`), which all workers of a container share and which are free again when a
  worker is killed. `PICTURE_SLOTS` must stay below the number of gunicorn workers, so one always remains for pages.
- **Import pictures:** an import downloads its first 20 pictures, for at most 15 seconds, which leaves room below
  gunicorn's 30 second timeout. The other recipes keep their image URL. The operator fetches those pictures by running
  `download_recipe_images` by hand; there is deliberately no cron job.

## Alternatives considered

- **A background queue for pictures and imports:** keeps the workers free, but needs a queue and a worker process.
- **Redis for shared counts and locks:** exact across processes, but one more service, as in 0003.
- **Only more workers or container memory limits:** move the threshold, but one account can still reach it.
- **A cron job for the remaining import pictures:** would download whatever users enter, unattended, for a rare case.

## Consequences

- Good: slow image servers or Gemini can no longer hold all web workers, and few pictures are in memory at once.
- Good: no new service or dependency.
- Bad: rates count per process, as in 0003: with three workers a user can reach up to three times the web and API rate,
  plus the MCP server's own, and a restart resets the counts.
- Bad: when both slots are taken, a download or generation is refused at once and an upload after five seconds. The
  user has to try again; a recipe whose download was refused is saved without a picture.
- Bad: recipes from a large import stay without a picture until the operator runs the command.
- Bad: ordinary web pages still have no rate limit; that would be the job of nginx.
