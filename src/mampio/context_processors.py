"""Template context shared by every page."""

from django.http import HttpRequest
from django.utils.translation import get_language

# The imprint and the privacy policy live on the website mampio.com, one page per language. The German page has
# its own address; every other language gets the English one.
IMPRINT_URLS = {"de": "https://mampio.com/de/impressum.html"}
DEFAULT_IMPRINT_URL = "https://mampio.com/imprint.html"
PRIVACY_ANCHORS = {"de": "#datenschutz"}
DEFAULT_PRIVACY_ANCHOR = "#privacy"


def legal_links(request: HttpRequest) -> dict[str, str]:
    """Return `imprint_url` and `privacy_url` on mampio.com for the active language."""
    language = get_language() or ""
    imprint_url = IMPRINT_URLS.get(language, DEFAULT_IMPRINT_URL)
    return {
        "imprint_url": imprint_url,
        "privacy_url": imprint_url + PRIVACY_ANCHORS.get(language, DEFAULT_PRIVACY_ANCHOR),
    }
