// Adds a passkey without leaving the page, through /passkeys/new/ (PasskeyCreateView): quietly right after a
// password sign-in where the browser supports it (conditional create), and with one click on the home page's hint.
// Needs the browser's own WebAuthn JSON helpers; without them the hint's link opens the add page instead.
const supported = Boolean(
  window.PublicKeyCredential?.parseCreationOptionsFromJSON && navigator.credentials?.create,
);

// The quiet request waits until the browser decides; a click on the hint must stop it before its own prompt.
const quietRequest = new AbortController();

async function createPasskey(url, csrf, mediation, signal) {
  const optionsResponse = await fetch(url, { headers: { Accept: "application/json" } });
  if (!optionsResponse.ok) return optionsResponse;
  const { creation_options: options } = await optionsResponse.json();
  const credential = await navigator.credentials.create({
    publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options.publicKey),
    ...(mediation ? { mediation } : {}),
    ...(signal ? { signal } : {}),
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
    const response = await createPasskey(
      marker.dataset.passkeyUpgrade,
      marker.dataset.csrf,
      "conditional",
      quietRequest.signal,
    );
    if (!response.ok) console.warn("Passkey upgrade refused", response.status);
  } catch (error) {
    // The browser declines quietly when it has no saved password to upgrade; that is expected, not a failure.
    if (error.name !== "AbortError")
      console.info("Passkey upgrade skipped", error.name, error.message);
  }
}

async function addWithOneClick(link) {
  quietRequest.abort();
  try {
    const response = await createPasskey(link.dataset.passkeyAdd, link.dataset.csrf);
    if (response.ok) {
      window.location.reload();
      return;
    }
    // 403 is expected: the sign-in is too old, and the add page confirms access first.
    if (response.status !== 403) console.error("Passkey could not be saved", response.status);
  } catch (error) {
    if (error.name === "NotAllowedError") return; // The user closed the browser's prompt.
    console.error(error);
  }
  // Whatever went wrong, the add page lets the user try again and says what happened.
  window.location.assign(link.href);
}

// A browser without WebAuthn has no use for the hint; the settings explain why (passkey-support.js).
if (!window.PublicKeyCredential) document.getElementById("passkey-hint")?.remove();

const marker = document.querySelector("[data-passkey-upgrade]");
if (marker) upgradeQuietly(marker);

document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-passkey-add]");
  if (!link || !supported) return;
  event.preventDefault();
  addWithOneClick(link);
});
