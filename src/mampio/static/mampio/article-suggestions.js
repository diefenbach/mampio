// Suggest the user's saved articles (the #articles datalist) under every name input in an .article-field:
// the add-item form, the list editor rows and the recipe editor's ingredient rows.
import { findSuggestions } from "./suggestions.js";

const ARTICLE_INPUT = ".article-field input";
let suggestionSequence = 0;

function hideArticleSuggestions(field) {
  const list = field?.querySelector(".article-suggestions");
  const input = field?.querySelector("input");
  if (list) {
    list.hidden = true;
    list
      .querySelectorAll('[aria-selected="true"]')
      .forEach((option) => option.setAttribute("aria-selected", "false"));
  }
  if (input) {
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
}

function showArticleSuggestions(input) {
  const field = input.closest(".article-field");
  const list = field?.querySelector(".article-suggestions");
  if (!list) return;
  const query = input.value.trim().toLocaleLowerCase();
  if (document.activeElement !== input || !query) {
    hideArticleSuggestions(field);
    return;
  }
  if (!list.id) list.id = `article-suggestions-${++suggestionSequence}`;
  input.setAttribute("aria-controls", list.id);
  input.removeAttribute("aria-activedescendant");
  const names = findSuggestions(
    document.querySelectorAll("#articles option"),
    (option) => option.value && option.value.toLocaleLowerCase().includes(query),
  ).map((option) => option.value);
  list.replaceChildren(
    ...names.map((name, index) => {
      const item = document.createElement("li");
      item.setAttribute("role", "presentation");
      const button = document.createElement("button");
      button.type = "button";
      button.tabIndex = -1;
      button.id = `${list.id}-option-${index}`;
      button.className = "article-suggestion";
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", "false");
      button.textContent = name;
      item.append(button);
      return item;
    }),
  );
  const open = names.length > 0;
  list.hidden = !open;
  input.setAttribute("aria-expanded", String(open));
}

document.addEventListener("focusin", (event) => {
  if (event.target.matches?.(ARTICLE_INPUT)) showArticleSuggestions(event.target);
});
document.addEventListener("input", (event) => {
  if (event.target.matches?.(ARTICLE_INPUT)) showArticleSuggestions(event.target);
});
document.addEventListener("focusout", (event) => {
  const field = event.target.closest?.(".article-field");
  if (!field || field.contains(event.relatedTarget)) return;
  hideArticleSuggestions(field);
});
document.addEventListener("mousedown", (event) => {
  if (event.target.closest?.(".article-suggestion")) event.preventDefault();
});
document.addEventListener("click", (event) => {
  const button = event.target.closest?.(".article-suggestion");
  if (!button) return;
  const field = button.closest(".article-field");
  const input = field.querySelector("input");
  input.value = button.textContent;
  // Like typing: the list pages fill the department from it and the editors note the change.
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
  hideArticleSuggestions(field);
});
document.addEventListener("keydown", (event) => {
  const input = event.target;
  if (event.isComposing || !input.matches?.(ARTICLE_INPUT)) return;
  const field = input.closest(".article-field");
  const list = field.querySelector(".article-suggestions");
  if (event.key === "Escape") {
    hideArticleSuggestions(field);
    return;
  }
  if (event.key === "Enter" && !list.hidden && input.hasAttribute("aria-activedescendant")) {
    event.preventDefault();
    document.getElementById(input.getAttribute("aria-activedescendant"))?.click();
    return;
  }
  if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
  event.preventDefault();
  if (list.hidden) showArticleSuggestions(input);
  if (list.hidden) return;
  const options = [...list.querySelectorAll("button")];
  if (!options.length) return;
  const current = options.findIndex(
    (option) => option.id === input.getAttribute("aria-activedescendant"),
  );
  const direction = event.key === "ArrowDown" ? 1 : -1;
  const next =
    current < 0
      ? direction === 1
        ? 0
        : options.length - 1
      : (current + direction + options.length) % options.length;
  options.forEach((option, index) => option.setAttribute("aria-selected", String(index === next)));
  input.setAttribute("aria-activedescendant", options[next].id);
  options[next].scrollIntoView({ block: "nearest" });
});
