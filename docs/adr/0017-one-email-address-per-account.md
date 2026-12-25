# 0017. One email address per account, which counts only once it is confirmed

**Status:** Accepted, 2026-12-24

## Context

allauth lets an account hold any number of email addresses, and anyone can enter any address without confirming it.
allauth also matches such unconfirmed addresses. The security audit of 2026-12-24 (finding H1) proved an attack with
it: an attacker adds the victim's address to their own account and waits. The victim's first Google or Apple sign-in
landed in the attacker's account, where the attacker's API token read everything the victim saved. A password reset
for the address set the password of the attacker's account.

Nobody used a second address: on 2026-12-24 production had 4 addresses for 4 users.

## Decision

- **An account has one email address.** `ACCOUNT_CHANGE_EMAIL = True`: a new address is pending until it is confirmed
  and then replaces the old one. The account section of the settings links to the page that changes it; no page adds,
  lists, or chooses between addresses.
- **An address belongs to the account that confirmed it.** A pending change is still an unconfirmed address, so the
  limit alone does not stop the attack. `owner_of_email` in
  [`accounts/email_ownership.py`](https://github.com/diefenbach/mampio/blob/main/src/accounts/email_ownership.py)
  decides which account a Google or Apple sign-in connects to and who gets a password reset link. An address that is
  only pending elsewhere counts as free, so its owner can sign up (`ACCOUNT_PREVENT_ENUMERATION = "strict"` and
  `AgeConfirmationForm.clean`).
- **One exception: a sign-up nobody finished.** The account signed up with the address also gets the reset link or the
  Google or Apple connection while it is unused: no sign-in ever, no connected account, API token, device token, or
  passkey. Its old password stops working at that moment, and the address must still be confirmed.

## Alternatives considered

- **`ACCOUNT_MAX_EMAIL_ADDRESSES = 1` as well:** allauth refuses it together with `ACCOUNT_CHANGE_EMAIL` with a
  critical system check, because a pending change is stored as a second address. With `ACCOUNT_CHANGE_EMAIL` the limit
  is not needed.
- **Switch off `SOCIALACCOUNT_EMAIL_AUTHENTICATION`:** closes the attack by a setting alone, but people who signed up
  by email could no longer simply use Google or Apple.
- **Delete other accounts' unconfirmed entries when the owner appears:** changes other accounts' data; ignoring the
  entries has the same effect.
- **No exception for unfinished sign-ups:** simpler, but someone who never confirmed could never use the address
  again, and anyone could block an address by signing up with it.

## Consequences

- Good: an address entered in an account catches neither its owner's sign-in nor their password reset, and does not
  block their sign-up.
- Good: "the account's address" is unambiguous everywhere: the settings, mails, and confirming the account deletion.
- Bad: nobody can sign in with two addresses. Someone who uses Google with another address than their account's can
  connect it in the settings instead.
- Bad: the check overrides allauth's `authenticate_by_email` and `send_password_reset_mail` and relies on its
  `account_already_exists`; read allauth's changelog for them before an update. The tests in
  `src/mampio/tests/attacks/auth/test_email_ownership.py` run the attacks through the real flows.
- Bad: an account from `createsuperuser` that was only used in the admin has no confirmed address and gets no reset
  link; confirm it once, or use `manage.py changepassword`.
