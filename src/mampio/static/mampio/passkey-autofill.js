// Sign-in page: offer saved passkeys in the email field's autofill (WebAuthn conditional mediation). allauth only
// ships the button flow, so this asks allauth's passkey view for options and submits allauth's #mfa_login form.
const form = document.getElementById("mfa_login");
const credentialInput = document.getElementById("mfa_credential");
const button = document.getElementById("passkey_login");
let pending = null;

async function offerPasskeys() {
  const controller = new AbortController();
  pending = controller;
  try {
    const response = await fetch(form.action, { headers: { Accept: "application/json" } });
    if (!response.ok) return;
    const { request_options: options } = await response.json();
    const credential = await window.webauthnJSON.get({
      ...options,
      mediation: "conditional",
      signal: controller.signal,
    });
    credentialInput.value = JSON.stringify(credential);
    form.submit();
  } catch (error) {
    // Stays silent on the page: this offer runs in the background, without the user having asked for a passkey.
    if (error.name !== "AbortError") console.error(error);
  }
}

if (
  form &&
  credentialInput &&
  (await window.PublicKeyCredential?.isConditionalMediationAvailable?.())
) {
  // The button starts its own request with a new challenge, so the waiting autofill request stops first.
  button?.addEventListener("click", () => pending?.abort(), { capture: true });
  // allauth reports a cancelled or failed button prompt this way; offer the passkeys in the field again.
  document.addEventListener("allauth.error", () => offerPasskeys());
  offerPasskeys();
}
