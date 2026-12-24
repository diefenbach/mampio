"""Attack tests: every known attack path on Mampio, played through the web UI, the REST API and the MCP server as an
attacker would, so that a lost check fails the suite. Each test asserts the refusal and that nothing changed in the
database or leaked in the answer.

- ``access/``: another user's records by ID, the admin, shared recipes.
- ``auth/``: requests without a sign-in, wrong and withdrawn tokens, signing in.
- ``input/``: forged requests (CSRF), script injection (XSS), open redirects, malformed input.
- ``limits/``: input above a size limit.

Attacks played in the modules of the feature they belong to: private addresses behind picture URLs (SSRF,
``test_image_download.py``) and request rates (``test_rate_limits.py``).

Covered on merge of sec-*, to be moved here then:

- sec-email: taking over an account through a Google or Apple sign-in with an unverified address, and through a
  password reset for one.
- sec-chain: tokens that outlive a password reset, sensitive changes from an old session without confirming access,
  password guessing at the admin login, secrets in error reports.
- sec-dos: many or very long recipe lines, many or slow picture downloads in one import.
"""
