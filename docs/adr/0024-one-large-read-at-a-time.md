# 0024. One large read at a time

**Status:** Accepted, 2026-12-27. Adds to [0019](0019-limits-on-expensive-work.md), which stays in force.

## Context

A full sync (`GET /api/v1/sync/changes/` without `since`), a sync with an old `since` and a page of 200 long recipes
(`GET /api/v1/recipes/`) work out the ingredients of every recipe step. For an account near its size limits each takes
seconds of CPU. Production has three single-request workers, so three such requests at once block every page, and the
request limits of [0003](0003-rate-limits-drf-throttling-locmem.md) allow far more than three.

## Decision

- **One slot per container** for large reads: a file lock (`flock`) like the picture slots of 0019, in
  [`workload.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/workload.py). It is held from before the
  recipes' lines are read until the JSON is rendered, and is free again after an error or when the worker is killed.
- **Large** means more than 1,000,000 characters of steps and ingredient names in the answer (`LARGE_READ_TEXT`). The time
  grows with the text, not with the number of recipes. The database adds the lengths up in 3 ms for a
  normal account and about 30 ms for one at the limit of 50,000 recipe lines. A normal account has about 200,000.
- **No waiting:** when the slot is taken the answer is at once 429 `too_many_requests` with `Retry-After: 10`. A waiting
  request would hold a worker as well.
- It covers the three reads above and `POST /api/v1/recipes/reorder/`, whose answer has every recipe.

Measured on a Mac with three gunicorn workers, three requests at once by an account with 2,000 recipes, 50,000 recipe
lines, 50,000 items and 6.4 million characters: before, all three took 3.1 s and the sign-in page waited 2.5 s; after,
one took 2.7 s, two were refused in 0.03 s and the sign-in page took 0.01 s.

## Alternatives considered

- **20 full syncs per user and hour:** does not help against three at the same time, counts per process, and leaves out the
  old `since` and the recipe list. A refused app would also hold back its queued writes for up to an hour.
- **Waiting a few seconds for the slot:** friendlier to a second device, but the waiting requests block the pages again.
- **Counting recipes or lines:** simpler, but 5,000 long lines cost six times as much as 5,000 short ones.
- **Storing the step ingredients:** removes the cost, but needs invalidation and depends on the language.
- **503 instead of 429:** the app and the picture slots already use 429 with `Retry-After`.

## Consequences

- Good: large reads alone can no longer block the pages, and small accounts never wait for them.
- Bad: together with two pictures (0019), a large read can still hold all three workers for some seconds. A fourth
  worker would remove that.
- Bad: one user who keeps sending large reads makes the large reads of others fail for that time.
- Bad: reads just below the limit are not bounded; each takes up to about 0.6 s on the Mac.
- Bad: the app up to build 8 retries on its own only while writes are queued. Refused at the first sync after signing in,
  it stays empty until it is reopened, refreshed or something is written.
- Bad: the slot does not make a read faster. An account with 50,000 lines and 2,000 characters in every step (50 million)
  takes 13.5 s on the Mac, and may exceed gunicorn's 30 second timeout on the server.
- Bad: a recipe import (30 an hour) also returns its recipes with step ingredients and does not take the slot.
