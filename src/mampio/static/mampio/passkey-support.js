// Says so when passkeys do not work: explains why the passkey actions are missing in a browser without WebAuthn.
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
