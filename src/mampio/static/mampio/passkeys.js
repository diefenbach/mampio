// Adds a passkey quietly right after a password sign-in, through /passkeys/new/ (PasskeyCreateView), where the
// browser supports it (conditional create) and has its own WebAuthn JSON helpers.
const supported = Boolean(
  window.PublicKeyCredential?.parseCreationOptionsFromJSON && navigator.credentials?.create,
);

async function createPasskey(url, csrf) {
  const optionsResponse = await fetch(url, { headers: { Accept: "application/json" } });
  if (!optionsResponse.ok) return optionsResponse;
  const { creation_options: options } = await optionsResponse.json();
  const credential = await navigator.credentials.create({
    publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options.publicKey),
    mediation: "conditional",
  });
  return fetch(url, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      "X-CSRFToken": csrf,
    },
    body: JSON.stringify({ credential: credential.toJSON() }),
  });
}

async function upgradeQuietly(marker) {
  if (!supported) return;
  const capabilities = await PublicKeyCredential.getClientCapabilities?.();
  if (!capabilities?.conditionalCreate) return;
  try {
    const response = await createPasskey(marker.dataset.passkeyUpgrade, marker.dataset.csrf);
    if (!response.ok) console.warn("Passkey upgrade refused", response.status);
  } catch (error) {
    // The browser declines quietly when it has no saved password to upgrade; that is expected, not a failure.
    console.info("Passkey upgrade skipped", error.name, error.message);
  }
}

const marker = document.querySelector("[data-passkey-upgrade]");
if (marker) upgradeQuietly(marker);
