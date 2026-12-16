// Settings API card and help page: show or hide the personal token (also inside the connection snippets), copy it,
// and remember which client's connection instructions were open last.
const MASK = "••••••••••••••••••••";
const CLIENT_KEY = "mampio.apiClient";

function setRevealed(card, revealed) {
  const value = card.querySelector("[data-api-token]");
  if (!value) return;
  const token = value.dataset.apiToken;
  value.textContent = revealed ? token : MASK;
  for (const slot of card.querySelectorAll("[data-api-token-slot]"))
    slot.textContent = revealed ? token : "<your-token>";
  const toggle = card.querySelector("[data-api-token-toggle]");
  toggle.querySelector("[data-api-token-toggle-label]").textContent = revealed
    ? toggle.dataset.hideLabel
    : toggle.dataset.showLabel;
  toggle.querySelector(".bi").className = revealed ? "bi bi-eye-slash" : "bi bi-eye";
  card.toggleAttribute("data-revealed", revealed);
}

async function copy(button, text) {
  await navigator.clipboard.writeText(text);
  const label = button.querySelector("[data-api-copy-label]");
  const original = label.textContent;
  label.textContent = button.dataset.copiedLabel;
  setTimeout(() => {
    label.textContent = original;
  }, 1500);
}

document.addEventListener("click", async (event) => {
  const card = event.target.closest("[data-api-card]");
  if (!card) return;
  if (event.target.closest("[data-api-token-toggle]")) {
    setRevealed(card, !card.hasAttribute("data-revealed"));
    return;
  }
  const button = event.target.closest("[data-api-copy], [data-api-copy-target]");
  if (!button) return;
  const text =
    button.dataset.apiCopy ?? document.getElementById(button.dataset.apiCopyTarget).textContent;
  await copy(button, text);
});

function restoreClient(card) {
  const tab = card.querySelector(`[data-api-client="${localStorage.getItem(CLIENT_KEY)}"]`);
  if (tab) globalThis.bootstrap.Tab.getOrCreateInstance(tab).show();
}

document.addEventListener("shown.bs.tab", (event) => {
  const client = event.target.dataset.apiClient;
  if (client) localStorage.setItem(CLIENT_KEY, client);
});

globalThis.htmx?.onLoad((element) => {
  const cards = element.matches?.("[data-api-card]")
    ? [element]
    : [...(element.querySelectorAll?.("[data-api-card]") ?? [])];
  for (const card of cards) {
    setRevealed(card, card.hasAttribute("data-revealed"));
    restoreClient(card);
  }
});
