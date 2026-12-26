"""Template context shared by every page."""

from django.http import HttpRequest

from accounts.adapter import PASSKEY_UPGRADE_SESSION_KEY, signed_in_recently
from django.utils.translation import get_language

# The help, the roadmap, the legal pages and the guide to connecting Claude live on the website mampio.com, one
# page per language. German has its own pages; every other language gets the English ones.
LEGAL_URLS = {
    "de": {
        "help_url": "https://mampio.com/de/hilfe/",
        "roadmap_url": "https://mampio.com/de/roadmap.html",
        "imprint_url": "https://mampio.com/de/impressum.html",
        "privacy_url": "https://mampio.com/de/datenschutz.html",
        "generated_pictures_url": "https://mampio.com/de/datenschutz.html#rezeptbilder",
        "terms_url": "https://mampio.com/de/nutzungsbedingungen.html",
        "claude_guide_url": "https://mampio.com/de/hilfe/claude.html",
    },
    "en": {
        "help_url": "https://mampio.com/help/",
        "roadmap_url": "https://mampio.com/roadmap.html",
        "imprint_url": "https://mampio.com/imprint.html",
        "privacy_url": "https://mampio.com/privacy.html",
        "generated_pictures_url": "https://mampio.com/privacy.html#recipe-pictures",
        "terms_url": "https://mampio.com/terms.html",
        "claude_guide_url": "https://mampio.com/help/claude.html",
    },
}
# Feedback goes to the GitHub issue forms of the repository, in English for every language.
FEEDBACK_URL = "https://github.com/diefenbach/mampio/issues/new/choose"


def legal_links(request: HttpRequest) -> dict[str, str]:
    """Return `help_url`, `roadmap_url`, `imprint_url`, `privacy_url`, `generated_pictures_url` (its section on AI
    pictures), `terms_url` and `claude_guide_url` on mampio.com for the active language, and `feedback_url`."""
    return {**LEGAL_URLS.get(get_language() or "", LEGAL_URLS["en"]), "feedback_url": FEEDBACK_URL}


def passkey_upgrade(request: HttpRequest) -> dict[str, bool]:
    """Return `passkey_upgrade`: true after a password sign-in of a user without a passkey, until passkeys.js has
    asked the browser to save one (PasskeyCreateView clears it) or the sign-in is no longer recent."""
    session = getattr(request, "session", None)
    if not session or not session.get(PASSKEY_UPGRADE_SESSION_KEY):
        return {"passkey_upgrade": False}
    if not signed_in_recently(request):
        del session[PASSKEY_UPGRADE_SESSION_KEY]
        return {"passkey_upgrade": False}
    return {"passkey_upgrade": True}
