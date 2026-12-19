import { postJson, showSaveError } from "./mampio.js";

import "./editor.js";
// The list, article and department editors open from here through HTMX, so their side bar and change state load too.
import "./editor-side.js";
import "./editor-changes.js";
import { findSuggestions } from "./suggestions.js";

// The item name in the add-item form and in every list editor row.
const ARTICLE_INPUT = ".article-field input";
let suggestionSequence = 0;

function fillDepartment(input) {
  const row = input.closest(".editor-line, form");
  const select = row?.querySelector('select[name="department"], select[name$="-department"]');
  if (!select) return;
  const name = input.value.trim().replace(/\s+/g, " ").toLocaleLowerCase();
  const article = [...document.querySelectorAll("#articles option")].find(
    (option) => option.value.toLocaleLowerCase() === name,
  );
  select.value = article?.dataset.department ?? "";
  select.dispatchEvent(new Event("change", { bubbles: true }));
}

document.addEventListener("input", (event) => {
  if (
    event.target.matches?.(
      '.article-field input[name=name], #list-editor-form input[name$="-name"]',
    )
  )
    fillDepartment(event.target);
});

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
  fillDepartment(input);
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
// The side bar's "Add item" opens the add-item form like its own toggle, brings it into view and focuses the name.
document.addEventListener("click", (event) => {
  if (!event.target.closest?.("[data-open-item-form]")) return;
  const panel = document.querySelector(".item-form-panel");
  if (!panel) return;
  if (panel.open && panel.classList.contains("is-ready")) {
    panel.open = false;
    return;
  }
  panel.open = true;
  panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
  panel.querySelector('input[name="name"]')?.focus({ preventScroll: true });
});
// The side bar button mirrors the form's state (also when its X closes it): expanded, and a minus instead of the plus.
function syncSideAdd() {
  const panel = document.querySelector(".item-form-panel");
  const button = document.querySelector("[data-open-item-form]");
  if (!panel || !button) return;
  const open = panel.open && panel.classList.contains("is-ready");
  button.setAttribute("aria-expanded", String(open));
  button.classList.toggle("is-open", open);
  const icon = button.querySelector(".bi");
  icon?.classList.toggle("bi-plus-lg", !open);
  icon?.classList.toggle("bi-dash-lg", open);
}
document.addEventListener(
  "toggle",
  (event) => {
    if (event.target.matches?.(".item-form-panel")) syncSideAdd();
  },
  true,
);
document.addEventListener("htmx:oobAfterSwap", (event) => {
  if (event.detail.target.id === "item-form") {
    // Leave focus alone when the user already moved into the new form before this frame.
    requestAnimationFrame(() => {
      const form = document.getElementById("item-form");
      if (form?.contains(document.activeElement)) return;
      form?.querySelector('input[name="name"]')?.focus();
    });
  }
});

function syncDepartmentVisibility() {
  const container = document.getElementById("items");
  if (!container) return;
  const hiding = container.classList.contains("hide-completed");
  container.querySelectorAll(".department-group").forEach((group) => {
    group.hidden = hiding && !group.querySelector(".shopping-item:not(.checked)");
  });
}

document.addEventListener("htmx:afterSwap", syncDepartmentVisibility);

const boundLists = new WeakSet();

function bindShoppingList() {
  const itemsContainer = document.getElementById("items");
  if (!itemsContainer || boundLists.has(itemsContainer)) return;
  boundLists.add(itemsContainer);
  const checkedItemsToggle = document.getElementById("toggle-checked-items");
  // The add-item form starts collapsed to its button, unless it shows errors; opening it focuses the name.
  const itemFormPanel = document.querySelector(".item-form-panel");
  if (itemFormPanel) {
    if (!itemFormPanel.querySelector(".errorlist")) itemFormPanel.open = false;
    // From here the open attribute decides; until now mampio.css showed it collapsed (no flash).
    itemFormPanel.classList.add("is-ready");
    itemFormPanel.addEventListener("toggle", () => {
      if (itemFormPanel.open) itemFormPanel.querySelector('input[name="name"]')?.focus();
    });
  }
  const hideCompletedUrl = itemsContainer?.dataset.hideCompletedUrl;

  function setCompletedItemsHidden(hidden) {
    if (!itemsContainer || !checkedItemsToggle) return;
    itemsContainer.classList.toggle("hide-completed", hidden);
    itemsContainer.querySelectorAll(".shopping-item.checked").forEach((item) => {
      item.hidden = hidden;
    });
    syncDepartmentVisibility();
    const text = hidden
      ? checkedItemsToggle.dataset.labelShow
      : checkedItemsToggle.dataset.labelHide;
    const shortLabel = checkedItemsToggle.querySelector(".btn-label-short");
    if (shortLabel) {
      shortLabel.textContent = hidden
        ? checkedItemsToggle.dataset.shortLabelShow
        : checkedItemsToggle.dataset.shortLabelHide;
    }
    checkedItemsToggle.setAttribute("aria-label", text);
    checkedItemsToggle.setAttribute("title", text);
    const icon = checkedItemsToggle.querySelector(".bi");
    icon?.classList.toggle("bi-eye", hidden);
    icon?.classList.toggle("bi-eye-slash", !hidden);
    checkedItemsToggle.setAttribute("aria-pressed", hidden ? "true" : "false");
  }

  if (itemsContainer?.classList.contains("hide-completed")) {
    setCompletedItemsHidden(true);
  }

  checkedItemsToggle?.addEventListener("click", async () => {
    if (!itemsContainer || !hideCompletedUrl || checkedItemsToggle.disabled) return;
    const previous = itemsContainer.classList.contains("hide-completed");
    checkedItemsToggle.disabled = true;
    setCompletedItemsHidden(!previous);
    try {
      await postJson(hideCompletedUrl, { hide: !previous });
    } catch {
      setCompletedItemsHidden(previous);
      showSaveError();
    } finally {
      checkedItemsToggle.disabled = false;
    }
  });
  function completedItemCount() {
    return itemsContainer?.querySelectorAll(".shopping-item.checked").length ?? 0;
  }

  function syncDeleteCompletedControl() {
    const count = completedItemCount();
    const trigger = document.getElementById("delete-completed-trigger");
    if (trigger) trigger.disabled = count === 0;
    const body = document.getElementById("delete-completed-body");
    if (!body) return;
    if (count === 0) {
      body.textContent = "";
      return;
    }
    if (count === 1) {
      body.textContent = body.dataset.messageOne ?? "";
      return;
    }
    body.textContent = (body.dataset.messageMany ?? "").replaceAll("__COUNT__", String(count));
  }

  // HTMX refocuses a toggle that stays visible by its id. When completing hides the item,
  // focus moves to the nearest visible item after it, then before it, then "Show completed".
  let focusCandidates = [];
  itemsContainer.addEventListener("htmx:beforeSwap", (event) => {
    if (event.target !== itemsContainer) return;
    const ids = [...itemsContainer.querySelectorAll(".shopping-item")].map(
      (item) => item.dataset.itemId,
    );
    const current = ids.indexOf(document.activeElement?.closest(".shopping-item")?.dataset.itemId);
    focusCandidates =
      current < 0 ? [] : [...ids.slice(current + 1), ...ids.slice(0, current).reverse()];
  });

  syncDeleteCompletedControl();
  itemsContainer.addEventListener("htmx:afterSwap", (event) => {
    if (event.target.closest?.("#items") || event.target.classList?.contains("shopping-item")) {
      syncDeleteCompletedControl();
    }
    if (event.target !== itemsContainer || !focusCandidates.length) return;
    if (document.activeElement === document.body) {
      const next = focusCandidates
        .map((id) => itemsContainer.querySelector(`.shopping-item[data-item-id="${id}"]`))
        .find((item) => item?.checkVisibility());
      (next?.querySelector("button") ?? checkedItemsToggle)?.focus();
    }
    focusCandidates = [];
  });
}

document.addEventListener("htmx:load", bindShoppingList);
document.addEventListener("htmx:historyRestore", bindShoppingList);
bindShoppingList();
