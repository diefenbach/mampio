"""Neutral day-first English dates ("14 Dec 2026") instead of Django's US defaults ("12/14/2026").

Only the display formats change; anything not set here, such as input formats, falls back to Django's English locale.
"""

DATE_FORMAT = "j F Y"
SHORT_DATE_FORMAT = "j M Y"
