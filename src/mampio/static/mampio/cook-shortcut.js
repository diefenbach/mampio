// Recipe page: a single key (C in English, K in German, from the Cook link) opens the cooking mode.
const isTyping = (element) =>
  element instanceof HTMLElement &&
  (element.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(element.tagName));

document.addEventListener("keydown", (event) => {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || event.repeat) return;
  if (isTyping(event.target) || document.querySelector(".modal.show")) return;
  const link = document.querySelector("[data-cook-shortcut]");
  if (!link || event.key.toLowerCase() !== link.dataset.cookShortcut.toLowerCase()) return;
  event.preventDefault();
  window.location.assign(link.href);
});
