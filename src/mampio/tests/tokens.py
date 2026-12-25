"""Test helper: a personal API token in plain text, which the application itself shows only once."""

import re
from typing import NamedTuple

from accounts.models import ApiToken, User


class PlainToken(NamedTuple):
    """A token as a client holds it."""

    key: str


def token_for(user: User) -> PlainToken:
    """Return the user's token, the same at every call, so that fixtures can share it."""
    key = f"{user.pk:040x}"
    ApiToken.objects.get_or_create(user=user, defaults={"key_hash": ApiToken.hash_key(key)})
    return PlainToken(key)


def shown_token(content: str) -> str | None:
    """Return the personal token readable on a page, if any."""
    found = re.search(r"<code[^>]*data-api-token[^>]*>([0-9a-f]{40})</code>", content)
    return found.group(1) if found else None
