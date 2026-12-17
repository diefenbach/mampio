# 0013. Browser tests run only locally, for now

**Status:** Accepted, 2026-12-17. Temporary: a new ADR supersedes this one when the browser tests return to CI.

## Context

The Playwright browser tests in `e2e/` ran in CI as three parallel shards (`e2e shard 1` to `3`, selected by
`E2E_SHARD` in `e2e/conftest.py`) behind the required check `e2e`. A few of them fail in CI again and again while
they pass locally on their own, so pull requests went red for reasons unrelated to their change: PR #141, #142, and
#144 (twice in a row), and `main` after #142. The tests seen failing are:

- `e2e/test_shopping_flow.py::test_edit_mode_starts_off_and_resets_when_the_page_reloads`
- `e2e/test_list_editor_flow.py::test_edit_mode_toggle_matches_editing_state_after_history_navigation`
- `e2e/test_recipe_favorites_flow.py::test_recipe_search_and_favorites_flow[chromium-390]`
- `e2e/test_department_editor_flow.py::test_departments_are_edited_as_one_private_draft[chromium-1280]`

The cause is not found yet; most likely a test waits for an element that HTMX is still swapping.

## Decision

The browser tests leave CI for now. The jobs `e2e-shard` and `e2e` are removed from
[`.github/workflows/ci-cd.yml`](https://github.com/diefenbach/mampio/blob/main/.github/workflows/ci-cd.yml), and
branch protection no longer requires `e2e`. `bin/test` still runs them, and they must pass locally before a merge
is asked for (`AGENTS.md`). The shard code in `e2e/conftest.py` stays, so the jobs can come back unchanged once
the flaky tests are stable.

## Alternatives considered

- **Retries or reruns of failed tests:** makes CI green, but hides real timing bugs in the pages and in the
  tests.
- **Fix every flaky test first and keep them in CI:** the right end state, and still planned, but it blocks every
  pull request until the cause is found.

## Consequences

- Good: CI is green or red for the change at hand again, and runs faster.
- Bad: a regression in a browser flow can reach `main` unnoticed when nobody runs `bin/test` before merging.
- Bad: the coverage badge shows only the unit test coverage, so it drops.
- Bad: branch protection requires one check less; it must be added back with the jobs.
