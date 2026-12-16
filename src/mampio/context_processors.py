"""Template context shared by every page."""

from django.http import HttpRequest
from django.utils.translation import get_language

# The roadmap and the legal pages live on the website mampio.com, one page per language. German has its own pages;
# every other language gets the English ones.
LEGAL_URLS = {
    "de": {
        "roadmap_url": "https://mampio.com/de/roadmap.html",
        "imprint_url": "https://mampio.com/de/impressum.html",
        "privacy_url": "https://mampio.com/de/datenschutz.html",
        "terms_url": "https://mampio.com/de/nutzungsbedingungen.html",
    },
    "en": {
        "roadmap_url": "https://mampio.com/roadmap.html",
        "imprint_url": "https://mampio.com/imprint.html",
        "privacy_url": "https://mampio.com/privacy.html",
        "terms_url": "https://mampio.com/terms.html",
    },
}
# Feedback goes to the GitHub issue forms of the repository, in English for every language.
FEEDBACK_URL = "https://github.com/diefenbach/mampio/issues/new/choose"


def legal_links(request: HttpRequest) -> dict[str, str]:
    """Return `roadmap_url`, `imprint_url`, `privacy_url` and `terms_url` on mampio.com for the active language,
    and `feedback_url`."""
    return {**LEGAL_URLS.get(get_language() or "", LEGAL_URLS["en"]), "feedback_url": FEEDBACK_URL}
