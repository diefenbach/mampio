"""Removes secrets and personal data from everything Mampio sends to Sentry (docs/adr/0021-sentry-reports-are-scrubbed.md).

Sentry's `send_default_pii=False` leaves out neither request bodies nor local variables, and it cannot know Mampio's
tokens, the secrets in its addresses, or an email address in an error message. The production settings switch the
first two off; `scrub_event` handles the rest.
"""

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sentry_sdk.types import Event, Hint

FILTERED = "[Filtered]"

# Request headers worth having in a report; every other one is dropped, so a new secret header cannot slip through.
REPORTED_HEADERS = frozenset(
    {"accept", "accept-language", "content-length", "content-type", "host", "hx-request", "user-agent"}
)

# Where Sentry keeps the part after the `?` of outgoing requests, without the address around it.
QUERY_KEYS = frozenset({"http.query", "http.fragment", "url.query", "url.fragment"})

SECRETS = (
    # The keys in the links of a password reset, an email confirmation and a shared recipe.
    (re.compile(r"(/password/reset/key/|/confirm-email/|/r/)[^/\s\"'?#>]+"), rf"\1{FILTERED}"),
    # Whatever follows the `?` of an address: OAuth codes, searches, signed picture addresses.
    (re.compile(r"((?:https?:/)?/[^\s?\"'<>]*)\?[^\s\"'<>]+"), rf"\1?{FILTERED}"),
    (re.compile(r"\b(Bearer|Token)\s+[^\s\"',]+", re.IGNORECASE), rf"\1 {FILTERED}"),
    # App device tokens, and personal tokens (40 hex digits), without the word Bearer in front.
    (re.compile(r"\bmpa_[\w-]+"), FILTERED),
    (re.compile(r"\b[0-9a-f]{40}\b"), FILTERED),
    (re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+"), FILTERED),
)


def scrub_event(event: "Event", hint: "Hint") -> "Event":
    """Return the event without secrets and personal data; for Sentry's before_send and before_send_transaction.

    Of the request only method, address without query, and harmless headers stay; the command line goes. In all other
    texts, such as error messages, log records and breadcrumbs, tokens, secret links, and email addresses are replaced.
    """
    request = event.get("request")
    if request:
        headers = request.get("headers")
        kept: dict[str, object] = {key: request[key] for key in ("method", "url") if key in request}
        if isinstance(headers, dict):
            kept["headers"] = {name: value for name, value in headers.items() if name.lower() in REPORTED_HEADERS}
        event["request"] = kept
    event.pop("user", None)
    # The command line: `manage.py shell -c "..."` would send the whole program the operator typed.
    event.get("extra", {}).pop("sys.argv", None)
    return _scrub(event)


def _scrub(value: Any) -> Any:
    """Return the value with every secret in its texts replaced, at any depth. `Any`: Sentry's events are untyped JSON."""
    if isinstance(value, str):
        for pattern, replacement in SECRETS:
            value = pattern.sub(replacement, value)
        return value
    if isinstance(value, dict):
        return {key: FILTERED if key in QUERY_KEYS else _scrub(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub(item) for item in value]
    return value
