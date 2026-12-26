# 0023. Apple tokens are revoked when an account is deleted

**Status:** Accepted, 2026-12-26. Adds to [0010](0010-sign-in-with-apple.md) and
[0012](0012-native-app-sync-and-device-tokens.md), which stay in force.

## Context

App Store guideline 5.1.1(v) asks apps with Sign in with Apple to revoke the user's Apple tokens when the account is
deleted. Apple's [`/auth/revoke`](https://developer.apple.com/documentation/signinwithapplerestapi/revoke-tokens) needs a
refresh or access token and the client it was issued to: the Services ID for the web, the bundle ID for the app.
Mampio had neither. The app hands over only an ID token. The web sign-in receives a refresh token, but allauth drops it:
`SOCIALACCOUNT_STORE_TOKENS` is off, and `SocialAccount.extra_data` holds only the claims of the ID token (checked with
allauth 65.22.1 and 65.23.0, the versions used since Apple sign-in exists).

## Decision

- **The app sends a fresh authorization code with the deletion.** It asks `GET /api/v1/account/` whether Apple is
  connected, lets the user confirm with Apple, and sends `apple_authorization_code`. The server exchanges the code with
  the bundle ID and revokes the refresh token it gets, but only if the code belongs to the connected Apple account.
- **The web keeps the refresh token of a sign-in with Apple in that session**, nowhere else, and revokes it with the
  Services ID. Whoever signed in another way is told after the deletion to remove Mampio in the settings of their Apple
  Account, as Apple's [TN3194](https://developer.apple.com/documentation/technotes/tn3194-handling-account-deletions-and-revoking-tokens-for-sign-in-with-apple)
  asks for users without a token.
- **The deletion comes first.** Apple is asked after the transaction is committed, with allauth's timeout of five
  seconds, and an unreachable Apple is not asked again. A failure is logged without tokens or personal data and never
  changes the answer to the app. The web shows the same hint as above.

The code is in [`accounts/apple.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/apple.py) and
`services.delete_account`.

## Where the web's token lies, and for how long

Sessions are rows of the database table `django_session`, encoded but not encrypted. The token goes when the user logs
out or deletes the account. Without logging out it stays until the session expires, 14 days after it was last saved, and
then **until expired sessions are cleaned up**. A new password ends the other sessions at once, but their rows stay until that
browser comes back or they are cleaned up. Backups keep what the database held when they were made.

**Still to be set up in operation:** nothing in this repository cleans up expired sessions. A daily `manage.py clearsessions`
on the server is a precondition for the limit of about 15 days; without it the rows stay for good.

The token alone is of no use: every call to Apple also needs a client secret signed with the `.p8` key. It appears neither
in the export nor in the API, and a test with the production options checks that a failed revocation sends no token to
Sentry.

## Alternatives considered

- **Store refresh tokens for everyone** (`SOCIALACCOUNT_STORE_TOKENS`): covers every web session, but keeps a secret of
  every Apple and Google user for good, for something most never do.
- **Send the web user to Apple once more before deleting:** stores nothing and covers every session, but needs a way back
  of its own and one more step for the user.
- **Revoke before deleting:** a crash or a slow Apple could then stop the deletion.
- **Retry failed revocations later:** would keep a token of somebody who has just deleted their account.
- **Delete a user's sessions with a new password:** the table has no user column, so every session would have to be
  decoded; too much for a token that is useless without the key.

## Consequences

- Good: no migration, and no lasting Apple token.
- Bad: on the web, a user who signed in with a password, Google or a passkey has to remove Mampio at Apple themselves; so
  does a user of an old app version, which does not say so.
- Bad: deleting can take several seconds longer while Apple does not answer.
- Limit: the calls to Apple can only be tried on production with a real Apple Account. The tests replace Apple's endpoints.
- Limit: removing the connection in the settings or resetting the password does not revoke anything at Apple.
