import { copyText } from "./clipboard.js";

// Settings API card and help page: copy the new personal token or a connection snippet, and remember which
// client's connection instructions were open last, until the browser tab is closed. The copy label swaps through
// CSS (data-copied on the button), so the button does not change its width.
const CLIENT_KEY = "mampio.apiClient";

document.addEventListener("click", async (event) => {
  const card = event.target.closest("[data-api-card]");
  if (!card) return;
  const button = event.target.closest("[data-api-copy], [data-api-copy-target]");
  if (!button) return;
  if (button.dataset.apiCopyTarget) {
    const snippet = document.getElementById(button.dataset.apiCopyTarget);
    await copyText(button, snippet.textContent, snippet);
    return;
  }
  await copyText(button, button.dataset.apiCopy, card.querySelector("[data-api-token]"));
});

function restoreClient(card) {
  const tab = card.querySelector(`[data-api-client="${sessionStorage.getItem(CLIENT_KEY)}"]`);
  if (tab) globalThis.bootstrap.Tab.getOrCreateInstance(tab).show();
}

document.addEventListener("shown.bs.tab", (event) => {
  const client = event.target.dataset.apiClient;
  if (client) sessionStorage.setItem(CLIENT_KEY, client);
});

globalThis.htmx?.onLoad((element) => {
  const cards = element.matches?.("[data-api-card]")
    ? [element]
    : [...(element.querySelectorAll?.("[data-api-card]") ?? [])];
  for (const card of cards) restoreClient(card);
});
