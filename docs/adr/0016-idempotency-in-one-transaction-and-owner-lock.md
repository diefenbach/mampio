# 0016. Idempotency keys commit with their write, and one owner lock

**Status:** Accepted, 2026-12-24. Supersedes the "Idempotency keys" part of
[0012](0012-native-app-sync-and-device-tokens.md); the rest of 0012 stays.

## Context

0012 reserved a key in a transaction of its own, ran the write, and stored the response afterwards. A worker killed in
between left a key without a response: every retry got 409 for 30 days and held up the app's offline queue, although
the write may have been committed. Deleting the account with a key answered 500, because the key goes with the account.

Separately, parallel assistant calls that add to "today's list" each found no list and created one.

## Decision

- **One transaction per keyed write.** `IdempotencyMixin`
  ([`api/idempotency.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/api/idempotency.py)) opens a
  transaction around the whole API request. The key, the write and the stored response commit together; a server error
  or a killed worker undoes all three, and the key is free at once.
- **A repeat waits.** The unique constraint on user and key makes a parallel repeat wait for the first transaction. It
  then gets the stored response, or carries out the write after a rollback. The 409 `idempotency_in_progress` is gone.
- **Work after the commit is not covered.** Pictures from `image_url` are downloaded after the commit, so no lock is held
  during the download. The response as of the commit is stored first and updated with the outcome of the download.
- **Deleting the account ignores the key.** Nothing could be replayed: records and access token are deleted with it.
- **One owner lock, `FOR NO KEY UPDATE`.** `lock_owner_positions`
  ([`models.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/models.py)) locks the user's row. It covers
  finding or creating a list by title or for today, placing a new list or recipe first, both imports, and the daily
  limit for generated pictures. `NO KEY` still makes these writers take turns, but lets other transactions insert rows
  that refer to the user. With a plain `FOR UPDATE`, a writer holding a list and adding an article deadlocked with a
  writer holding the owner lock and waiting for that list.

Unchanged from 0012: responses are kept 30 days, the same key for another request answers 422, server errors are not
stored.

## Alternatives considered

- **Release a key without a response after five minutes:** small, but a write that was already committed is then carried
  out twice, and the app waits five minutes.
- **A distinct error for an unknown outcome:** never repeats a write, but the app cannot resolve it on its own.
- **Answer 409 while the first request runs, with an advisory lock:** keeps the old contract, but needs
  PostgreSQL-only code; the transaction is short, and the app would only retry.
- **`ATOMIC_REQUESTS` for everything:** also holds transactions open on the web pages, where a generated picture takes up
  to half a minute.
- **A unique constraint on user and date for today's list:** several lists on one day are allowed.

## Consequences

- Good: a retry never repeats a committed write, and a killed request blocks nothing.
- Good: parallel additions share one list. Lists that already exist twice are not merged.
- Bad: a keyed write holds its row locks until its response is stored, and a waiting repeat occupies a worker. API views
  with a key must therefore not call slow external services before the commit.
- Bad: if the process dies during a picture download, the replay shows the recipe without the picture, and the picture
  stays missing until `download_recipe_images` runs.
- Bad: files are outside the transaction. An upload whose transaction rolls back after the file was saved leaves a file
  that no recipe refers to.
