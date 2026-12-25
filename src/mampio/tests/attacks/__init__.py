"""Attack tests: every known attack path on Mampio, played through the web UI, the REST API and the MCP server as an
attacker would, so that a lost check fails the suite. Each test asserts the refusal and that nothing changed in the
database or leaked in the answer.

- ``access/``: another user's records by ID, the admin, shared recipes.
- ``auth/``: requests without a sign-in, wrong and withdrawn tokens, guessing passwords on the web and for the admin,
  taking over an account through an unconfirmed email address (Google, Apple, password reset), access that must end
  with a new password, sensitive changes from an old session.
- ``input/``: forged requests (CSRF), script injection (XSS), open redirects, malformed input.
- ``limits/``: input above a size limit, and work that keeps the server busy (DoS).

Attacks played in the modules of the feature they belong to:

- private addresses behind picture URLs (SSRF): ``test_image_download.py``
- request rates: ``test_rate_limits.py``
- a second email address, and a change of address the owner is not told about: ``test_change_email.py``
- tokens read from the database: ``test_api_token_hashing.py``
- secrets in error reports: ``test_sentry_scrubbing.py``
"""
