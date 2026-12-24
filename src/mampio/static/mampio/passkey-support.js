// Says so when passkeys do not work: explains why the passkey actions are missing in a browser without WebAuthn, and
// shows an error when creating a passkey, signing in with one or confirming access with one failed in the browser.
if (!window.PublicKeyCredential) {
  // allauth's own page for confirming access has no data attribute, only the button's ID.
  const actions = document.querySelectorAll("[data-passkey-action], #mfa_webauthn_reauthenticate");
  for (const action of actions) {
    if (action instanceof HTMLButtonElement) action.disabled = true;
    else action.remove();
  }
  for (const explanation of document.querySelectorAll("[data-passkey-unsupported]")) {
    explanation.hidden = false;
  }
}

// allauth reports a failed browser prompt this way and otherwise only logs it.
document.addEventListener("allauth.error", (event) => {
  const message = document.querySelector("[data-passkey-error]");
  // NotAllowedError: the user closed the browser's prompt.
  if (message) message.hidden = event.detail.exception?.name === "NotAllowedError";
});
