# 0011. Passkeys as one more way to sign in

**Status:** Accepted, 2026-12-17

## Context

Mampio signs people in with email and password, Google, or Apple. Passkeys (WebAuthn) let them sign in with Face
ID, a fingerprint, or the device lock instead, without a password to remember or leak. Browsers and password
managers can also save a passkey right after a password sign-in ("automatic passkey upgrade", WebAuthn
conditional create), so users get one without looking for a setting.

## Decision

Mampio uses django-allauth's MFA app (`allauth.mfa`, the `mfa` extra, which brings the `fido2` library) for
passkeys only: `MFA_SUPPORTED_TYPES = ["webauthn"]` and `MFA_PASSKEY_LOGIN_ENABLED`, no TOTP and no recovery codes
([`settings/base.py`](https://github.com/diefenbach/mampio/blob/main/src/project/settings/base.py)).

- **One more way to sign in, not a second factor.** allauth treats any authenticator as a second factor, so
  after adding a passkey a password or Google/Apple sign-in would also ask for it. Mampio's account adapter
  leaves allauth's MFA step out of the login stages
  ([`accounts/adapter.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/adapter.py)); password,
  Google, and Apple keep working on their own.
- **No sign-up with a passkey.** People create an account first (email with a confirmation link, Google, or
  Apple) and add a passkey afterwards. allauth's passkey sign-up needs email verification by code instead of the
  link Mampio uses.
- **Adding a passkey needs recent authentication.** allauth asks to confirm access before adding one: with the
  password, or, for accounts without a password (Google or Apple only), with a code sent to the verified email
  address (allauth's reauthentication by code). Mampio's adapter also counts a sign-in younger than
  `ACCOUNT_REAUTHENTICATION_TIMEOUT` (five minutes) as recent authentication, so right after signing in nobody is
  asked twice.
- **Getting a passkey in one step.** After a password sign-in of a user without a passkey, the next page asks the
  browser to save one quietly (conditional create), where it can. The home page's hint creates one with one click.
  Both use `/passkeys/new/`
  ([`passkey_views.py`](https://github.com/diefenbach/mampio/blob/main/src/mampio/passkey_views.py),
  [`passkeys.js`](https://github.com/diefenbach/mampio/blob/main/src/mampio/static/mampio/passkeys.js)), which
  serves only users without a passkey and only within that recent-authentication window, and stores the
  credential through allauth's form and flow. The sign-in page's email field offers saved passkeys through the
  browser's autofill (conditional mediation,
  [`passkey-autofill.js`](https://github.com/diefenbach/mampio/blob/main/src/mampio/static/mampio/passkey-autofill.js)).

## Alternatives considered

- **Passkeys as a second factor (allauth's default):** safer against a stolen password, but a lost phone would
  lock people out of their password sign-in too, and without recovery codes there is no way back but support.
- **Passkey sign-up:** one step less for new users, but Mampio would have to switch email confirmation from a
  link to a code for everybody.
- **A separate WebAuthn library (`webauthn`, `django-otp-webauthn`):** more code of our own for registration,
  sign-in, and management pages; allauth already runs Mampio's accounts and sessions.
- **Only allauth's rule for recent authentication:** allauth counts only an explicit confirmation of access, so
  the one-step passkey right after signing in would always ask for the password first.

## Consequences

- Good: people can sign in with Face ID or a fingerprint; supporting browsers offer a passkey without any setting.
- Good: no new service; passkeys live in the `mfa_authenticator` table next to the account.
- Bad: one more dependency with lasting impact (`fido2`), and Mampio calls a few of allauth's internal functions
  (`allauth.mfa.webauthn.internal`, `allauth.account.internal.flows`) for the one-step passkey; allauth is pinned
  below 66, and the tests break when they change.
- Bad: for five minutes after any sign-in, actions that allauth protects with a confirmation of access (adding or
  removing a passkey, connected accounts) do not ask again. A session stolen in exactly that window gets that much
  more.
- Bad: passkeys are tied to the domain. They do not work on `127.0.0.1` locally (use `localhost`), and moving
  Mampio to another domain would make every passkey stop working.
- Bad: the quiet upgrade depends on the browser: Chrome finishes it only for a password its own password manager
  filled in, so the end-to-end tests check Mampio's part (options fetched, browser asked without a prompt), not
  the browser's decision.
