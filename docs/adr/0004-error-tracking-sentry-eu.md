# 0004. Error tracking with Sentry in the EU region

**Status:** Accepted, 2026-12-16 ([#130](https://github.com/diefenbach/mampio/pull/130))

## Context

With public users, production errors must reach the maintainer with a traceback, not only the container log.
Error reports must not carry personal data, and the data should stay in the EU.

## Decision

The production settings start `sentry-sdk` with the Django integration only when `SENTRY_DSN` is set
([`settings/production.py`](https://github.com/diefenbach/mampio/blob/main/src/project/settings/production.py)): `send_default_pii=False`,
`traces_sample_rate=0.05`, environment from `SENTRY_ENVIRONMENT`. The MCP server loads the same settings and
reports to the same project. Errors still go to stderr. The Sentry organisation `mampio` lives in Sentry's EU
region (`de.sentry.io`); the region is chosen by the DSN, not by code.

## Alternatives considered

- **Container logs only:** no alerting and no grouping of errors.
- **Self-hosted Sentry or GlitchTip:** full control of the data, but one more system to run and update.

## Consequences

- Good: errors from the web app and the MCP server are grouped, alerted and come with tracebacks; development,
  tests and CI stay unchanged.
- Good: no user IP, cookies or request bodies are sent by default.
- Bad: error data goes to a third-party processor; 5 % tracing uses quota.
- Bad: no release is set (the image carries no version), so errors are not tied to a deploy.
