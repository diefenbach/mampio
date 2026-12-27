# 0025. No name or picture from Google and Apple

**Status:** Accepted, 2026-12-27. Supersedes the part of [0010](0010-sign-in-with-apple.md) that asks Apple for the
name.

## Context

The web sign-in asked Apple for the name and Google for the profile, and allauth stored what came back: first and last
name on the user, and with Google also the address of the profile picture. Only the Django admin ever showed the name;
no feature uses it. Personal data without a use should not be collected. The iPhone app stopped asking with build 9.

## Decision

- **Mampio asks no provider for a name or picture.** The scopes in
  [`settings/base.py`](https://github.com/diefenbach/mampio/blob/main/src/project/settings/base.py) are `openid email` for
  Google and `email` for Apple.
- **What a provider sends all the same is dropped** before anything is stored, for the web and the app, in
  `SocialAccountAdapter.populate_user`
  ([`accounts/adapter.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/adapter.py)). App builds before 9
  still ask Google for the profile.
- **Accounts are matched as before:** by the provider's identifier, then by the verified email address.
- **Names stored earlier stay.** There is no cleanup; the privacy policy says that older accounts may still have one.

## Alternatives considered

- **Only narrower scopes:** older app builds would still bring names into the database.
- **Deleting the stored names too:** decided against; they go when the account is deleted.

## Consequences

- Good: Mampio holds less personal data, and Google and Apple ask the user to share less.
- Bad: the name fields in the admin stay empty for new accounts and are filled only for some older ones.
- A provider's stored answer is replaced at each sign-in, so a name or picture address in it disappears with the next
  one. The name on the user stays.
- A feature that needs a name has to ask the user for it.
