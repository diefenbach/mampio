# 0021. Sentry reports are scrubbed before they leave

**Status:** Accepted, 2026-12-24. Adds to [0004](0004-error-tracking-sentry-eu.md), which stays in force.

## Context

0004 relied on `send_default_pii=False` to keep personal data out of Sentry. The security audit of 2026-12-24 (finding
M6) showed that this is not enough: events carried the password from a request body, tokens from local variables, and
email addresses. Error messages, log records and addresses hold secrets too, such as the key of a password reset link.

## Decision

- The production settings switch off request bodies (`max_request_body_size="never"`) and local variables
  (`include_local_variables=False`).
- `scrub_event` in [`project/sentry.py`](https://github.com/diefenbach/mampio/blob/main/src/project/sentry.py) runs on every error and trace. Of a request it keeps
  method, address without query, and a short list of harmless headers. It drops the command line, which holds whole
  programs for `manage.py shell -c`. In all other texts it replaces tokens, the keys in reset, confirmation and share
  links, query strings, and email addresses.
- Headers are allowed by name, not forbidden by name, so a new secret header is left out without anybody thinking of it.

## Alternatives considered

- **Only the two settings:** the tests still found tokens, reset links and email addresses in error messages, log
  records and addresses.
- **Scrubbing rules in Sentry itself:** the data has already left the server then, and the rules are not in the code.
- **Sentry's own `EventScrubber` with more names:** works by field name and does not look into texts.

## Consequences

- Good: a test starts the real SDK with the production options and checks what would be sent.
- Bad: errors are harder to debug without the values of variables and without the body.
- Bad: the texts are searched for patterns. A new kind of token or secret link needs a new pattern, and a person's name in
  an error message is not recognised, so personal data stays out of messages by convention.
- An error inside `scrub_event` means the event is not sent; it still reaches the container log.
