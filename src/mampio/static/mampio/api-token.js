// Settings API card and help page: copy the new personal token or a connection snippet, and remember which
// client's connection instructions were open last. The copy label swaps through CSS (data-copied on the button),
// so the button does not change its width.
const CLIENT_KEY = "mampio.apiClient";

async function copy(button, text) {
  await navigator.clipboard.writeText(text);
  button.setAttribute("data-copied", "");
  setTimeout(() => button.removeAttribute("data-copied"), 1500);
}

document.addEventListener("click", async (event) => {
  const card = event.target.closest("[data-api-card]");
  if (!card) return;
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
  for (const card of cards) restoreClient(card);
});
