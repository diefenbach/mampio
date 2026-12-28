# 0026. Expired sync data is deleted every night

**Status:** Proposed, 2026-12-28. Once accepted, it supersedes the part of [0012](0012-native-app-sync-and-device-tokens.md)
that leaves the cleanup to the feed and to the next write. The retention periods of 0012 and
[0016](0016-idempotency-in-one-transaction-and-owner-lock.md) stay.

## Context

The server keeps the responses to keyed writes for 30 days and tombstones for 90 days. Both were deleted only when
the same user synced or wrote again. For someone who stopped using the app they stayed until the account was deleted,
and a stored response can contain a recipe that its owner has deleted since. Tombstones also arise for users who only
ever used the web. The privacy policy is to name both periods, so they must hold for everyone.

## Decision

- **A management command, run by cron every night,** deletes the expired data of all users:
  [`delete_expired_sync_data`](https://github.com/diefenbach/mampio/blob/main/src/mampio/management/commands/delete_expired_sync_data.py).
  What counts as expired is defined once, in
  [`services.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/services.py), for the command and for requests.
- **The cleanup on use stays.** A key older than 30 days is forgotten on time, and the periods hold for active users even
  when cron does not run.
- **Tombstones live one minute longer than 90 days.** The feed reaches `SYNC_OVERLAP` further back than the cursor, so the
  oldest cursor it accepts still gets every deletion. An older one answers 410 as before, and the app syncs everything again.
- **Short transactions that never wait.** The command deletes at most 1,000 records per transaction and skips rows that
  a request has locked (`SKIP LOCKED`). It therefore cannot deadlock with a request that deletes the same user's records.
- **No new index.** With 300,000 tombstones and 100,000 responses in a local PostgreSQL 17, finding the expired ones took
  1 ms and 26 ms.

## Alternatives considered

- **Only the cleanup on use:** no cron job, but the periods do not hold for users who stay away.
- **Delete at random during other users' requests:** no cron job either, but unpredictable, and it slows down requests.
- **A task queue with a scheduler (such as Celery beat):** a service of its own for one small job a day.
- **An index on the time columns:** a migration and slower writes, to save milliseconds once a night.

## Consequences

- Good: the periods hold for every account, whether or not it still syncs.
- Bad: they depend on a cron job outside this repository. Without it the old behaviour is back, and nothing in Mampio
  reports that.
- Data can outlive its period by up to a day, until the next run, and longer in backups made before it.
