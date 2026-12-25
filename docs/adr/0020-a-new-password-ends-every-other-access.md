# 0020. A new password ends every other access

**Status:** Accepted, 2026-12-24. Supersedes the part of [0012](0012-native-app-sync-and-device-tokens.md) that kept
devices signed in when the password changes.

## Context

Tokens for assistants and app devices do not expire. Until now they also survived a new password: the security audit of
2026-12-24 (finding M1) reset a password and could still read the account with both kinds of token. An intruder could
also have added a passkey or their own Google account and keep signing in with it. So the one thing people do after a
break-in did not end it.

## Decision

- **Every new password deletes the personal API token and all device tokens.** This happens in `User.save`
  ([`accounts/models.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/models.py)), so it holds for a reset, a change on the web or in the app, the
  Django admin and `manage.py changepassword`. Django itself ends the sessions of other browsers.
- **A reset also removes all passkeys, connected Google and Apple accounts, and unconfirmed email addresses**
  ([`accounts/signals.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/signals.py)). A change does not: it needs the old password, which somebody with a
  borrowed session does not have, and adding a sign-in asks for it too.
- **There is always a way in:** the new password is saved first, and a confirmed address, or the only one, stays.
- The user is told on the next page what was signed out and removed.

## Alternatives considered

- **A checkbox "also sign out apps and assistants" on a change:** one more decision for the user, and the safe answer is
  almost always yes.
- **Handling it in allauth's signals only:** misses the Django admin and `changepassword`.
- **Listing the passkeys and accounts after a reset for the user to check:** friendlier, but leaves an intruder in until
  somebody looks.

## Consequences

- Good: a reset ends a break-in, whatever the intruder had added.
- Good: the owner's own Google or Apple account with the account's address connects again at the next sign-in.
- Bad: after a new password, people connect their assistants and sign in on their phones again; after a reset they also
  add their passkeys again. That includes people who merely forgot the password.
- Bad: the app is signed out of the REST API even when the change was made in it.
- Bad: `User.save` relies on Django's private `_password`, its marker for a new password; the tests break if it goes.
- Limit: a second address that an intruder confirmed stays after a reset, because it may just as well be the owner's.
