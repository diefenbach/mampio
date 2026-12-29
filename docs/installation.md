# Installation

## Requirements

- Python 3.15 (CI and the Docker image use it too)
- [uv](https://docs.astral.sh/uv/)
- Docker, for the local PostgreSQL service
- Chromium, once, if you run the browser tests

## Local development

```sh
bin/setup   # dependencies, .env with new secrets, local PostgreSQL, migrations; safe to run again
uv run --env-file .env python src/manage.py createsuperuser
bin/run     # app at http://127.0.0.1:8050, MCP server at http://127.0.0.1:8051/mcp
```

`docker-compose.yaml` is only the local PostgreSQL, bound to `127.0.0.1:5450` with its data in the Docker volume `mampio_postgres`. Read database settings from `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT`. Do not introduce `DATABASE_URL`. Development settings enable `DEBUG`, so Django serves static files from `src/mampio/static/`.

## Accounts

People sign up at `/accounts/signup/` with their email address and a password, and sign in with their email address. Sign-up sends a confirmation link, and nobody can sign in before confirming. Every way to create an account requires the box "I confirm that I am at least 18 years old." (`accounts.signup_form.AgeConfirmationForm`), the minimum age in the terms of use; the answer is not stored. Locally the mail is printed in the `runserver` terminal. **Forgot password?** on the sign-in page sends a reset link. The Django admin (`/admin/`) uses the same sign-in page, so wrong passwords are limited there too (five per account in five minutes, counted per web worker) and a passkey works. An operator made with `createsuperuser` confirms the email address at the first sign-in, so sending mail must work.

The user model is `accounts.User`: the email address is the login and is unique ignoring case, and there is no username. `createsuperuser` asks for an email address. An account created with `createsuperuser` has no confirmed address yet, so confirm it once through the link that the first sign-in sends. An account has one email address, and only a confirmed address receives a password reset link or is matched by a Google or Apple sign-in ([ADR 0017](adr/0017-one-email-address-per-account.md)).

A local database from before 25 November 2026 has the old migration history and the old user table. Drop it and start a fresh one, then run `migrate` again.

### Google sign-in

The "Continue with Google" button appears only when `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set. Create an OAuth client of type *Web application* in the Google Cloud console (APIs & Services → Credentials) and add these authorized redirect URIs:

```text
http://127.0.0.1:8050/accounts/google/login/callback/
https://app.mampio.com/accounts/google/login/callback/
```

A Google sign-in with an address that already has an account signs in to that account and links Google to it. Otherwise a sign-up page asks to confirm the minimum age and then creates a new, confirmed account.

### Apple sign-in

The "Continue with Apple" button appears only when `APPLE_CLIENT_ID`, `APPLE_KEY_ID`, `APPLE_TEAM_ID` and `APPLE_PRIVATE_KEY` are all set. In the Apple Developer portal (Certificates, Identifiers & Profiles):

1. **App ID:** register one with the capability *Sign in with Apple* enabled.
2. **Services ID:** register one (for example `com.mampio.app.web`), enable *Sign in with Apple* for it, and pick the App ID as its primary App ID. Under *Configure*, add the domain `app.mampio.com` and the return URL below. The Services ID is `APPLE_CLIENT_ID`.
3. **Key:** create a key with *Sign in with Apple* enabled for the App ID and download the `.p8` file (Apple offers it only once). The key's ID is `APPLE_KEY_ID`, the file's content is `APPLE_PRIVATE_KEY`.
4. **Team ID:** shown at the top right of the portal and under *Membership details*; it is `APPLE_TEAM_ID`.

```text
https://app.mampio.com/accounts/apple/login/callback/
```

Apple sends its answer as a cross-site `POST` to that URL; allauth keeps the state in a short-lived cookie of its own, so no CSRF or cookie setting needs to change. An env file holds the private key on one line: write its line breaks as `\n` (for example `awk 'NR>1{printf "\\n"}{printf "%s",$0}' AuthKey_<key-id>.p8`); the settings turn them back into line breaks.

Apple accepts neither `localhost` nor `127.0.0.1` as a domain or return URL, so the real flow can only be tried on production. Locally, the tests cover it with Apple's token endpoint and key check replaced.

An Apple sign-in with an address that already has an account signs in to that account and links Apple to it, as with Google. A user who chooses *Hide My Email* gets an address at `privaterelay.appleid.com`; it matches no account, so Apple sign-in then creates a new, confirmed account after the same sign-up page. Apple forwards mail to these addresses only from registered senders: under *Services → Sign in with Apple for Email Communication*, register the domain `mampio.com` and the sender `noreply@mampio.com` (the `DJANGO_DEFAULT_FROM_EMAIL`), and make sure the domain passes SPF; otherwise password-reset and other mails never arrive.

### Passkeys

Passkeys use django-allauth's MFA app (`allauth.mfa`, with the `fido2` library) and need no configuration: `MFA_SUPPORTED_TYPES = ["webauthn"]` and `MFA_PASSKEY_LOGIN_ENABLED` are set in `settings/base.py`. The browser ties a passkey to the domain it was made on, so a passkey made on `app.mampio.com` works only there.

WebAuthn needs a domain name and a secure context. Locally, open the app at `http://localhost:8050/` instead of `http://127.0.0.1:8050/`: browsers treat `http://localhost` as secure, but refuse passkeys on an IP address. `localhost` is in the default `ALLOWED_HOSTS` of the development settings.

Passkeys are only one more way to sign in, never a second factor, and there is no sign-up with a passkey: see [ADR 0011](adr/0011-passkeys.md).

### The iPhone app

The native app signs in through allauth's headless API at `/_allauth/app/v1/` and gets one access token per device for the REST API ({doc}`sync`, [ADR 0012](adr/0012-native-app-sync-and-device-tokens.md)). Email and password sign-in need no configuration. For the rest:

- **Sign in with Apple:** set `APPLE_APP_CLIENT_ID` to the app's bundle ID (`com.mampio.app`) next to the four Apple variables above, and enable *Sign in with Apple* for that App ID. The app sends Apple's identity token; the server accepts only tokens issued for this bundle ID. The key (`APPLE_KEY_ID`) must be enabled for this App ID too: when an account is deleted, the server uses it to revoke the app's access at Apple ([ADR 0023](adr/0023-apple-tokens-are-revoked-on-account-deletion.md)).
- **Google:** create an OAuth client of type *iOS* for the bundle ID in the Google Cloud console and set its client ID as `GOOGLE_APP_CLIENT_ID`, next to the web client's two variables.
- **Passkeys:** with `APPLE_TEAM_ID` and `APPLE_APP_CLIENT_ID` set, `/.well-known/apple-app-site-association` names the app (`<team-id>.<bundle-id>`) under `webcredentials`, so the app may use the passkeys of `app.mampio.com`. iOS fetches the file over HTTPS without redirects; Nginx must pass `/.well-known/` on to the app. The app needs the *Associated Domains* entitlement `webcredentials:app.mampio.com`.

The app's client IDs are only added when the web sign-in of that provider is configured.

## MCP locally

`bin/run` starts the MCP server next to the app at `http://127.0.0.1:8051/mcp`. Create a token in the settings of the web app and send it as `Authorization: Bearer <token>`. See {doc}`mcp`.

## Production

GitHub Actions builds an image on every push to `main` that changes runtime files:

```text
ghcr.io/diefenbach/mampio:<commit-date>-<short-sha>
```

The deploy workflow runs `iqpp_prod/scripts/deploy.sh` on the server. It backs up the database, migrates, collects static files, restarts `mampio` and `mampio-mcp`, and checks the site. Only then does it write `MAMPIO_IMAGE` in the Compose `.env`; on failure the previous image runs again. See `iqpp_prod/docs/deploy.md` for the details and the server setup.

Minimum Django environment on the server:

```ini
DJANGO_SECRET_KEY=<long-random-value>
DJANGO_ALLOWED_HOSTS=app.mampio.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://app.mampio.com
POSTGRES_DB=mampio
POSTGRES_USER=<user>
POSTGRES_PASSWORD=<password>
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
DJANGO_DEFAULT_FROM_EMAIL=Mampio <noreply@mampio.com>
EMAIL_HOST=<smtp-host>
EMAIL_PORT=587
EMAIL_HOST_USER=<smtp-user>
EMAIL_HOST_PASSWORD=<smtp-password>
EMAIL_USE_TLS=true
# Optional: enables "Continue with Google".
GOOGLE_CLIENT_ID=<client-id>
GOOGLE_CLIENT_SECRET=<client-secret>
# Optional: enables "Continue with Apple" (all four are needed).
APPLE_CLIENT_ID=<services-id>
APPLE_KEY_ID=<key-id>
APPLE_TEAM_ID=<team-id>
APPLE_PRIVATE_KEY=-----BEGIN PRIVATE KEY-----\n<key-lines>\n-----END PRIVATE KEY-----
# Optional: native sign-in from the iPhone app (see "The iPhone app").
APPLE_APP_CLIENT_ID=com.mampio.app
GOOGLE_APP_CLIENT_ID=<ios-client-id>
# Optional: generated recipe pictures; without it the feature is hidden.
GEMINI_API_KEY=<ai-studio-key>
# Optional: reports errors to Sentry.
SENTRY_DSN=<dsn>
SENTRY_ENVIRONMENT=production
```

Production refuses to start without `DJANGO_DEFAULT_FROM_EMAIL` and `EMAIL_HOST`, because sign-up needs confirmation mail. Use `EMAIL_USE_SSL=true` with `EMAIL_USE_TLS=false` for port 465.

With `SENTRY_DSN` set, the web app and the MCP server (both load the production settings) report unhandled errors and error log records to Sentry and send 5 % of requests as traces. Request bodies, cookies, local variables, most headers and the command line are never sent, and `project.sentry.scrub_event` replaces tokens, secret links, query strings and email addresses in every remaining text. It cannot recognise other personal data, such as a name, so keep that out of error and log messages. `SENTRY_ENVIRONMENT` names the environment (default `production`). Without `SENTRY_DSN`, Sentry stays off. Errors still go to the container log either way.

The deploy script runs migrations and `collectstatic`. Static files go to a shared Nginx volume at `/static/`. Production stores them with a content hash in the name (`project.storage.HashedStaticFilesStorage`, Django's `ManifestStaticFilesStorage` that also rewrites ES module imports), so Nginx can let browsers cache `/static/` for good and a deploy still reaches every browser at once. A `{% static %}` path that is not collected makes that page fail with a server error, because hashed names are looked up in the manifest. `collectstatic` does not read templates, so a test (`test_every_static_path_in_the_templates_is_collected`) checks every `{% static %}` path in the templates against the manifest; it requires literal paths so it can see all of them. A CSS `url()` to a missing file makes `collectstatic` fail in the CI image probe. Uploaded recipe pictures go to `/media/`. Do not commit `src/staticfiles/` or `src/media/`.

Nginx must be the only proxy in front of the app and must append the client's address to `X-Forwarded-For` (`proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`). The sign-in limits and the API limits take the client IP from the last entry (`TRUSTED_PROXY_COUNT = 1` in the base settings); with another proxy in front, such as a CDN, raise that count, or all clients share one limit.

Recipe pictures given as an image URL are downloaded and stored when a recipe is saved (`src/mampio/image_download.py`: only public `http`/`https` addresses, at most 3 redirects, 10 seconds and 5 MB, re-encoded as WebP of at most 1600 px). Recipes saved before this existed may have an image URL but no stored picture; they show the placeholder until their picture is downloaded with:

```bash
docker exec mampio python manage.py download_recipe_images --dry-run   # count only
docker exec mampio python manage.py download_recipe_images             # download
```

`--user <id>` limits both to one user. The command prints only counts and recipe IDs; recipes whose picture fails are listed by ID and keep the placeholder.

Every picture is re-encoded before it is stored, which drops metadata such as GPS coordinates. Pictures uploaded in the app until December 2026 were stored as they came, and uploaded or generated files replaced through an image URL were left on disk. This read-only check finds both:

```bash
docker exec mampio python manage.py check_recipe_pictures
```

It prints the number of pictures checked, the IDs of recipes whose picture has GPS data or is missing or unreadable, and the number and size of files in the media volume that no recipe refers to. It never prints titles, file names or coordinates, and it changes nothing. A picture saved while it runs can be counted as an unreferenced file, so run it again before deleting anything.

### Generated recipe pictures

Users can have a picture generated for a recipe, with the button on its page or through an AI assistant. Mampio asks Google's Gemini image model (`gemini-3.1-flash-image`) for a realistic photo, built from the recipe's title and ingredient names, stores it like an uploaded picture (WebP of at most 1600 px; a replaced file is deleted), and marks it as AI-generated.

The feature is optional and needs `GEMINI_API_KEY` in the production `.env`, read by both `mampio` and `mampio-mcp`; restart both after changing it. Without the key the button and the help section are hidden and the MCP tool answers with an error. Create the key in [Google AI Studio](https://aistudio.google.com/) in a Google project of its own for Mampio, with billing enabled: the paid tier does not use the prompts for training, and costs and quota stay visible per app. Check [Google's pricing](https://ai.google.dev/gemini-api/docs/pricing) for the cost per picture. Each user can generate 3 pictures per day; change this for one user in the Django admin under **Users**, field **Generated pictures per day** (0 means none). The limit of 50 per day for all users together is a constant in `src/mampio/services.py`; set a budget alert in the Google project as well.

A request to Gemini is given up after 25 seconds, below gunicorn's default worker timeout of 30 seconds.

The management command `generate_recipe_image` does the same for the operator. It is not bound to the daily limits and replaces any picture of the given recipe:

```bash
python manage.py generate_recipe_image 42 --user 1                   # replace the picture of recipe 42
python manage.py generate_recipe_image --missing --user 1            # every recipe of user 1 without a picture
python manage.py generate_recipe_image --missing --user 1 --output /tmp/previews   # only write the files
```

`--user` is always required; a recipe ID of another user is refused. `--missing` never touches a recipe that has a picture. `--prompt "..."` adds hints to the prompt. Without `--output` the pictures are stored; with it they are only written to that folder as `recipe-<id>.webp`. The command prints recipe IDs and counts. A recipe that fails (for example HTTP 429 when the quota is used up, or an invalid key) is reported with Google's status and message, the others still run, and the command ends with an error listing the failed IDs. To undo a picture, remove it in the editor.

To roll back, run `gh workflow run deploy.yml -R diefenbach/mampio -f tag=<older-tag>`.

### Nightly cleanup

The server keeps the responses to the app's writes for 30 days and a note of every deleted record (type, ID and time) for 90 days ({doc}`sync`). Syncing removes a user's own expired data; for everyone who no longer uses the app, or never did, cron has to run this every night:

```bash
docker exec mampio python manage.py delete_expired_sync_data
```

It deletes the expired data of all users and prints only two counts. It may run at any time and more than once: it works in short transactions, skips what a request is deleting at that moment, and leaves everything that is not expired alone. If it was not run for a while, the next run catches up. The decision is recorded in ADR 0026.

### Logs

Production logs warnings and errors from Django and the app, with traceback, to stderr. Gunicorn writes every request and its own messages to the same stream. Read both on the server with `docker logs --since 1h mampio`, and the MCP server with `docker logs mampio-mcp`. Nginx logs every request for all sites to its own container log; each line starts with the host name, so `docker logs nginx 2>&1 | grep '^app.mampio.com'` shows Mampio. The containers `nginx`, `postgres`, `mampio` and `mampio-mcp` log to the server's journal, which deletes entries by age, after 5 to 6 days and never later than 7; `docker logs` reads them from there. `iqpp_prod/docs/deploy.md` lists the deploy and backup logs.
