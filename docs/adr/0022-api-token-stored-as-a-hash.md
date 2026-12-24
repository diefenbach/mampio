# 0022. The personal API token is stored as a hash, shown once, and created only after confirming access

**Status:** Accepted, 2026-12-24. Adds to [0005](0005-personal-api-token.md), which stays in force: one long-lived
personal token per user, for the REST API and MCP.

## Context

The token of 0005 was a row of Django REST framework's token table in plain text, and the settings and help pages
contained it at every visit. Whoever read the database or a backup, or sat at an unlocked browser for a minute, had
permanent access to the account (finding M2 of the security audit of 2026-12-24).

## Decision

- **Only the SHA-256 hash is stored**, in `accounts.ApiToken`
  ([`accounts/models.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/models.py)), like the device tokens of
  [0012](0012-native-app-sync-and-device-tokens.md). The tokens are random and long, so a plain, fast hash is enough.
- **The token is shown once**, in the answer to creating it. It is stored nowhere for a later page, so that answer is not a
  redirect.
- **Creating one needs recent authentication:** the password, or a code by email, unless the sign-in is younger than five
  minutes (`ACCOUNT_REAUTHENTICATION_REQUIRED`, see [0011](0011-passkeys.md)). The same holds for email addresses and
  connected Google and Apple accounts. Deleting a token never asks.
- **Existing tokens keep working.** The migration `accounts.0007` hashes them and deletes the plain text. The app
  `rest_framework.authtoken` stays installed, with an empty table, only so that the migration can run.

## Alternatives considered

- **Keep the plain text and only ask for the password before showing it:** closes the unlocked browser, not the database
  and its backups.
- **Encrypt the token so it can be shown again:** the key would lie on the same server.
- **Hash inside the REST framework's table:** its key column has 40 characters, and a hash there looks like a token.
- **Expire all tokens and let users create new ones:** simplest, but breaks every connected assistant.

## Consequences

- Good: neither the database nor a new backup gives access to an account through its token.
- Bad: a lost token cannot be looked up; a new one has to go into every client. The examples on the help page show a
  placeholder instead of the real token.
- Bad: the migration cannot be undone. After going back to an older version, users create new tokens.
- Bad: between the migration and the start of the new version, the old version accepts no personal token, for a few
  seconds in a deploy. A token created in that time does not work afterwards.
- Backups from before the change still hold plain tokens until they expire.
