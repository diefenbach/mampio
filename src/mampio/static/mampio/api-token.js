// Settings page, API card: show or hide the personal token and copy it.
const MASK = "••••••••••••••••••••";

function setRevealed(card, revealed) {
  const value = card.querySelector("[data-api-token]");
  if (!value) return;
  value.textContent = revealed ? value.dataset.apiToken : MASK;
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
  const button = event.target.closest("[data-api-copy]");
  if (button) await copy(button, button.dataset.apiCopy);
});

globalThis.htmx?.onLoad((element) => {
  const cards = element.matches?.("[data-api-card]")
    ? [element]
    : [...(element.querySelectorAll?.("[data-api-card]") ?? [])];
  for (const card of cards) setRevealed(card, card.hasAttribute("data-revealed"));
});
