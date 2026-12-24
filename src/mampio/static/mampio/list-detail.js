import { postJson, showSaveError } from "./mampio.js";

import "./editor.js";
// The list, article and department editors open from here through HTMX, so their side bar and change state load too.
import "./editor-side.js";
import "./editor-changes.js";
import "./article-suggestions.js";

// What fillDepartment wrote into a select, and the choice it replaced.
const filledDepartments = new WeakMap();

// Fill the department of a saved article. Any other name keeps the user's choice, or brings it back.
function fillDepartment(input) {
  const row = input.closest(".editor-line, form");
  const select = row?.querySelector('select[name="department"], select[name$="-department"]');
  if (!select) return;
  const name = input.value.trim().replace(/\s+/g, " ").toLocaleLowerCase();
  const article = [...document.querySelectorAll("#articles option")].find(
    (option) => option.value.toLocaleLowerCase() === name,
  );
  const filled = filledDepartments.get(select);
  const chosen = filled?.value === select.value ? filled.chosen : select.value;
  const value = article?.dataset.department ?? chosen;
  if (article?.dataset.department) filledDepartments.set(select, { value, chosen });
  else filledDepartments.delete(select);
  if (select.value === value) return;
  select.value = value;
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

// While an add waits in the queue on #items, its form is not locked yet: ignore a repeated submit.
const waitingForms = new WeakSet();
document.addEventListener(
  "submit",
  (event) => {
    if (!event.target.matches("#item-form form")) return;
    if (waitingForms.has(event.target)) {
      event.preventDefault();
      event.stopPropagation();
    }
    waitingForms.add(event.target);
  },
  true,
);
document.addEventListener("htmx:afterRequest", (event) => waitingForms.delete(event.detail.elt));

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
  // Send the state the user wants, not a toggle, so tapping a waiting item again does not undo it.
  itemsContainer.addEventListener("click", (event) => {
    const item = event.target.closest("button")?.closest(".shopping-item");
    if (!item) return;
    globalThis.htmx
      .ajax("POST", item.dataset.toggleUrl, {
        source: itemsContainer,
        event,
        target: itemsContainer,
        swap: "innerHTML",
        values: { checked: !item.classList.contains("checked") },
      })
      .catch(() => {}); // mampio.js shows failed saves.
  });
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
