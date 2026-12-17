# Mampio development conventions

Project-specific rules. General working rules and engineering principles come from the maintainer's global agent
conventions (`~/Development/agents/AGENTS.md`); where they disagree, this file wins.

- Keep the application Django-first. Use Django forms, templates, and class-based views where practical.
- The application is English-first. Write user-facing strings in English and mark them for translation. Add the German translation in `src/locale/de/LC_MESSAGES/django.po`.
- Keep browser JavaScript small. HTMX is preferred for partial page updates; SortableJS is reserved for item ordering.
- Templates: a fragment that belongs to one page and is rendered on its own for HTMX is a `{% partialdef %}` in that page; views render it as `"mampio/<page>.html#<name>"`. A piece used on several pages is a file in `templates/mampio/components/`, included with `{% include %}`. There are no `partials/` folders.
- All data is scoped to `request.user`; never trust an object ID without filtering through the current user.
  There are two deliberate exceptions. The Django admin is for the operator only and shows the lists, articles,
  and recipes of all users; grant staff access only to the operator, never to ordinary users. A recipe its owner
  explicitly shares gets a public read-only page at `/r/<share_token>/`, found only by its random token (never by
  ID); it shows that recipe alone, nothing about the owner, and answers 404 once sharing stops.
- Use Django's `BigAutoField` primary keys. Foreign keys must use `settings.AUTH_USER_MODEL`.
- Put business operations that are shared by the web UI and API in `mampio/services.py`.
- Use the environment-specific settings modules deliberately: `development` for local Django work, `production` in the Docker image, and `test` for pytest. Read configuration only from environment variables.
- Use `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and `POSTGRES_PORT` for database configuration; do not introduce `DATABASE_URL` or dotenv-loading dependencies.
- `docker-compose.yaml` exists only for the local PostgreSQL service (port 5450). Set up with `bin/setup`, start the app and the MCP server locally with `bin/run` (ports 8050 and 8051), and run every CI check with `bin/test`; the production Compose stack lives separately.
- Keep source assets in `src/mampio/static/`. Generated `staticfiles/` are production output for the shared Nginx volume and must never be committed.
- Every change goes through a branch and a pull request, including documentation-only and housekeeping changes (`docs/`, `AGENTS.md`, `README.md`, CI tweaks); never push to `main` directly, also not with admin rights that could bypass branch protection. Merge only after the required checks pass. Production deploy is still skipped when only non-runtime paths changed (see `.github/workflows/ci-cd.yml`).
- Git and pull requests (agents, for application work):
  - Before every commit that touches Python code, run `uv run ruff check src e2e` and `uv run pyright` (same as CI) and fix any findings first.
  - Push with `git push -u origin HEAD:your-branch` so the remote branch name matches the feature branch.
  - Updating a PR branch before a merge: if merging `origin/main` into it goes through without conflicts and nothing
    else changes, skip the local `bin/test` run and let CI on the new head decide. Run the local checks only after
    resolving conflicts or changing code.
  - Open the PR with `gh pr create --base main --head your-branch`.
- Keep Django model, service, API, permission, and view tests under `src/mampio/tests/`. Put browser journeys in `e2e/`, using Playwright through pytest-playwright. Browser tests run with `uv run pytest`; install Chromium once with `uv run playwright install chromium`.
- For HTMX state-changing requests outside a form, send Django's CSRF token explicitly. Cover the browser interaction with an E2E test when it is user-visible.
- pytest-xdist runs `uv run pytest` in parallel (`-n auto`).
- The browser tests (`e2e/`) run only locally with `bin/test`, not in CI: they are out of CI for now because they were flaky there, and come back once they are stabilised (ADR 0013, flaky e2e todo in `private/todos/todos.md`). Run them before asking for a merge.
- Do not add a PWA or SPA.

## Engineering principles

The general principles (YAGNI, TDD, DRY, typing, docstrings, skills) are in the maintainer's global agent
conventions. In this project:

- Application code is `src/mampio`, `src/project`, and `src/accounts`; typing and docstring rules apply
  there. ruff checks docstrings (`D100`–`D105`); test modules need only a module docstring. CI runs `uv run pyright` (standard mode, `[tool.pyright]` in `pyproject.toml`) and it must report no
  errors. Use `# pyright: ignore[<rule>]` only where the Django/DRF stubs cannot describe correct code, with a
  comment saying why. In views behind a login, get a typed user with `signed_in_user(request)`.
- Sources of truth: business rules in `mampio/services.py`, choices on the model, versions in
  `package.json` and `pyproject.toml`, settings in the settings modules.
- Project skills go in `.claude/skills/<name>/SKILL.md`.
