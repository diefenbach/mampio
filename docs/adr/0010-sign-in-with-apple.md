# 0010. Sign in with Apple next to Google

**Status:** Accepted, 2026-12-17. Partly superseded by [0025](0025-no-names-from-google-and-apple.md): Apple is no
longer asked for the name.

## Context

Mampio offers email sign-up and "Continue with Google". Many users, especially on iPhones, prefer to sign in with
their Apple ID. Apple is an external identity provider: it has its own developer account, keys, and rules, and it
lets users hide their real address behind a private relay address.

## Decision

Mampio adds django-allauth's Apple provider (`allauth.socialaccount.providers.apple`), configured like Google
only from the environment: `apple_provider_from_environment()` in
[`settings/base.py`](https://github.com/diefenbach/mampio/blob/main/src/project/settings/base.py) enables it when
the Services ID, Key ID, Team ID, and `.p8` private key are all set, and asks Apple for name and email. The
login and sign-up pages show a black "Continue with Apple" button, following Apple's guidelines
([`social_login.html`](https://github.com/diefenbach/mampio/blob/main/src/mampio/templates/account/snippets/social_login.html)).

The existing email rules stay: Apple verifies addresses, so an Apple sign-in with the address of an existing
account signs in to that account and links Apple to it (`SOCIALACCOUNT_EMAIL_AUTHENTICATION`). A *Hide My Email*
address (`@privaterelay.appleid.com`) matches no account, so it creates a new one; Mampio does not try to merge it
with an existing account.

## Alternatives considered

- **No Apple sign-in:** keeps one provider less, but leaves out users who do not want Google or a password.
- **A separate OAuth library or our own implementation:** allauth already handles Apple's `form_post` callback,
  its client-secret JWT, and the key check, and the project uses it for Google.
- **Linking relay addresses to existing accounts by asking the user:** more flows and states for a rare case; a
  user who wants one account can sign in with email and stay with it.

## Consequences

- Good: users can sign in with their Apple ID; the setup mirrors Google and stays off without configuration.
- Bad: one more external service. Mampio depends on Apple's availability and a paid Apple Developer membership;
  the `.p8` key is a secret that must be kept and rotated like the others.
- Bad: Apple accepts neither `localhost` nor `127.0.0.1` as a return URL, so the real flow can only be tried on
  production. Tests cover it locally with Apple's token endpoint and key check replaced.
- Bad: users who hide their email get a second account if they already have one with their real address, and
  mail to relay addresses arrives only after the sender domain and address are registered with Apple's private
  email relay (see [Installation](../installation.md)).
