"""pytest settings: SQLite, in-memory file storage, and plain static files."""

from tempfile import TemporaryDirectory

from .base import *  # noqa: F403
from .base import SRC_DIR

# Every pytest-xdist worker has its own picture slots, so parallel tests do not wait for each other.
_slots = TemporaryDirectory()
PICTURE_SLOTS_DIR = _slots.name
SECRET_KEY = "test-secret-key"
DEBUG = False
LANGUAGE_CODE = "en"
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": SRC_DIR / "test.sqlite3"}}
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
