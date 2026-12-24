import { copyText } from "./clipboard.js";

// Settings API card and help page: show or hide the personal token (also inside the connection snippets), copy
// it, and remember which client's connection instructions were open last. Button labels swap through CSS
// (data-revealed on the card, data-copied on the button), so no button changes its width.
const CLIENT_KEY = "mampio.apiClient";

function setRevealed(card, revealed) {
  const value = card.querySelector("[data-api-token]");
  if (!value) return;
  const token = value.dataset.apiToken;
  value.textContent = revealed ? token : "•".repeat(token.length);
  for (const slot of card.querySelectorAll("[data-api-token-slot]"))
    slot.textContent = revealed ? token : "<your-token>";
  card.querySelector("[data-api-token-toggle] .bi").className = revealed
    ? "bi bi-eye-slash"
    : "bi bi-eye";
  card.toggleAttribute("data-revealed", revealed);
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
  if (button.dataset.apiCopyTarget) {
    const snippet = document.getElementById(button.dataset.apiCopyTarget);
    await copyText(button, snippet.textContent, snippet);
    return;
  }
  // A masked token shows only dots, so there is nothing useful to select.
  const token = card.hasAttribute("data-revealed") ? card.querySelector("[data-api-token]") : null;
  await copyText(button, button.dataset.apiCopy, token);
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
