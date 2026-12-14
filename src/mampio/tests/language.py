"""Test helper: send requests with a browser language, as LocaleMiddleware reads it."""

from collections.abc import Iterator
from contextlib import contextmanager

from django.test import Client
from django.utils import translation


@contextmanager
def browser_language(client: Client, language: str) -> Iterator[None]:
    """Send the client's requests with this Accept-Language and activate it for code run in the block."""
    client.defaults["HTTP_ACCEPT_LANGUAGE"] = language
    try:
        with translation.override(language):
            yield
    finally:
        del client.defaults["HTTP_ACCEPT_LANGUAGE"]
