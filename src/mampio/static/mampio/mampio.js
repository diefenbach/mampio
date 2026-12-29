export async function postJson(url, body) {
  const token = document.querySelector("[name=csrfmiddlewaretoken]")?.value;
  const response = await fetch(url, {
    method: "POST",
    redirect: "error",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { "X-CSRFToken": token } : {}),
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`Request failed: ${response.status}`);
  clearError();
  return response;
}

// The one place that tells the user an action failed: #save-error in base.html, pinned to the top of the window.
// kind is "save", "load" or "copy". The message stays until it is closed, main is replaced, or the same request
// succeeds on a retry; without a request, any later success clears it.
let failedRequest;
let failedAt = 0;
export function showError(kind, request) {
  const alert = document.getElementById("save-error");
  if (!alert) return;
  failedRequest = request;
  failedAt = performance.now();
  placeError();
  alert.querySelector("[data-error-text]").textContent = alert.dataset[kind];
  alert.setAttribute("role", "alert");
  alert.hidden = false;
}

// An open dialog keeps the keyboard focus and hides the rest of the page from screen readers, so the message
// belongs inside it for as long as the dialog is open.
function placeError() {
  const alert = document.getElementById("save-error");
  const dialog = document.querySelector(".modal.show");
  if (!alert || alert.parentElement === (dialog ?? document.querySelector("main"))) return;
  if (dialog) dialog.append(alert);
  else document.querySelector("main").prepend(alert);
}
document.addEventListener("shown.bs.modal", placeError);
document.addEventListener("hidden.bs.modal", placeError);

export function showSaveError() {
  showError("save");
}

// A request that was already waiting when another one failed must not hide that failure.
function clearError(request, startedAt = Infinity) {
  const alert = document.getElementById("save-error");
  if (!alert) return;
  if (failedRequest ? failedRequest === request : startedAt > failedAt) alert.hidden = true;
}

document.addEventListener("click", (event) => {
  const alert = event.target.closest("#save-error");
  if (!alert || !event.target.closest(".btn-close")) return;
  alert.hidden = true;
  alert.closest(".modal")?.focus();
});

// Sortable instances own their cleanup, regardless of the calling page.
export function createSortable(element, options) {
  if (!element) return;
  const sortable = new globalThis.Sortable(element, { animation: 150, ...options });
  function cleanup(event) {
    if (event.target !== element) return;
    sortable.destroy();
    element.removeEventListener("htmx:beforeCleanupElement", cleanup);
  }
  element.addEventListener("htmx:beforeCleanupElement", cleanup);
  return sortable;
}

export function bindSortable(
  element,
  { draggable, datasetKey, field, url = element?.dataset.reorderUrl },
) {
  let previousOrder = [];
  let pending = false;
  const cards = () => [...element.querySelectorAll(draggable)];
  function syncControls() {
    const nodes = cards();
    nodes.forEach((node, index) => {
      const up = node.querySelector("[data-card-up]");
      const down = node.querySelector("[data-card-down]");
      if (up) up.disabled = pending || index === 0;
      if (down) down.disabled = pending || index === nodes.length - 1;
    });
  }
  async function saveOrder(focusButton) {
    pending = true;
    sortable.option("disabled", true);
    element.setAttribute("aria-busy", "true");
    syncControls();
    try {
      await postJson(url, { [field]: cards().map((node) => Number(node.dataset[datasetKey])) });
    } catch {
      previousOrder
        .filter((node) => node.parentElement === element)
        .forEach((node) => element.append(node));
      showSaveError();
    } finally {
      pending = false;
      sortable.option("disabled", false);
      element.removeAttribute("aria-busy");
      syncControls();
      if (focusButton) {
        const card = focusButton.closest(draggable);
        (focusButton.disabled
          ? (card.querySelector("[data-card-up]:enabled, [data-card-down]:enabled") ??
            card.querySelector(".drag-handle"))
          : focusButton
        )?.focus();
      }
    }
  }
  const sortable = createSortable(element, {
    handle: ".drag-handle",
    draggable,
    onStart() {
      previousOrder = [...element.children];
    },
    onEnd(event) {
      if (event.oldDraggableIndex !== event.newDraggableIndex) saveOrder();
    },
  });
  element.addEventListener("click", (event) => {
    const button = event.target.closest("[data-card-up], [data-card-down]");
    if (!button || pending) return;
    const card = button.closest(draggable);
    const nodes = cards();
    const index = nodes.indexOf(card);
    const up = button.hasAttribute("data-card-up");
    const neighbor = nodes[index + (up ? -1 : 1)];
    if (!neighbor) return;
    previousOrder = [...element.children];
    if (up) element.insertBefore(card, neighbor);
    else element.insertBefore(neighbor, card);
    saveOrder(button);
  });
  syncControls();
  return sortable;
}

document.body.addEventListener("htmx:configRequest", (event) => {
  const token = document.querySelector("[name=csrfmiddlewaretoken]")?.value;
  if (token) event.detail.headers["X-CSRFToken"] = token;
});

// Only swap explicitly marked item validation responses; leave other HTTP errors alone.
document.addEventListener("htmx:beforeSwap", (event) => {
  if (
    event.detail.xhr.status === 422 &&
    event.detail.xhr.getResponseHeader("X-Item-Form") === "true"
  ) {
    event.detail.shouldSwap = true;
    event.detail.isError = false;
  }
});

const boundPageElements = new WeakSet();

// Body keeps its editing class across main swaps and history, so every toggle mirrors it.
function showEditMode(button, editing) {
  const icon = button.querySelector("i");
  button.setAttribute("aria-pressed", editing ? "true" : "false");
  const text = editing ? button.dataset.labelOn : button.dataset.labelOff;
  button.setAttribute("aria-label", text);
  const label = button.querySelector(".btn-label");
  if (label) label.textContent = text;
  icon.classList.remove(editing ? icon.dataset.iconOff : icon.dataset.iconOn);
  icon.classList.add(editing ? icon.dataset.iconOn : icon.dataset.iconOff);
}

function bindPageElements() {
  document.querySelectorAll("[data-edit-toggle]").forEach((button) => {
    if (boundPageElements.has(button)) return;
    boundPageElements.add(button);
    showEditMode(button, document.body.classList.contains("editing"));
    button.addEventListener("click", () => {
      showEditMode(button, document.body.classList.toggle("editing"));
    });
  });

  document.querySelectorAll("[data-autohide]").forEach((element) => {
    if (boundPageElements.has(element)) return;
    boundPageElements.add(element);
    const delay = Number(element.dataset.autohide) || 3000;
    window.setTimeout(() => element.remove(), delay + 800);
  });

  document.querySelectorAll("[data-card-reorder]").forEach((container) => {
    if (boundPageElements.has(container)) return;
    boundPageElements.add(container);
    bindSortable(container, {
      draggable: "[data-list-id]",
      datasetKey: "listId",
      field: container.dataset.idField,
      url: container.dataset.cardReorder,
    });
  });
}

document.addEventListener("htmx:load", bindPageElements);
document.addEventListener("htmx:historyRestore", bindPageElements);
bindPageElements();

// Request data has already been collected at beforeRequest. Lock the draft only
// now, so its fields are still included in this request's submitted values.
// An editor becomes inert: nothing in it can be used, but nothing turns grey, so
// a quick save or cancel does not flicker. Only a slow one shows a spinner on the
// button that started it. The add-item form disables its own fields instead.
const pendingForms = new WeakMap();
const editorForms = "[data-editor-form]";
const draftForms = `${editorForms}, #item-form form`;
const spinnerDelay = 400;
document.addEventListener("htmx:beforeRequest", (event) => {
  if (
    document.querySelector('[data-editor-form][aria-busy="true"]') &&
    event.detail.target?.matches("main")
  ) {
    event.preventDefault();
    return;
  }
  // Cancel replaces main with its response, so it locks the editor like a save.
  const cancel = event.detail.elt.matches("[data-editor-cancel]");
  const form = cancel ? document.querySelector(editorForms) : event.detail.elt;
  if (!form?.matches(draftForms)) return;
  const state = { form };
  if (form.closest("#item-form")) {
    state.controls = [...form.querySelectorAll("input, textarea, select, button")];
    state.disabled = state.controls.map((control) => control.disabled);
    state.controls.forEach((control) => {
      control.disabled = true;
    });
  } else {
    state.inert = form.closest("main") ?? form;
    state.inert.inert = true;
    const trigger = cancel
      ? event.detail.elt
      : (event.detail.requestConfig?.triggeringEvent?.submitter ??
        form.querySelector('[type="submit"]'));
    state.trigger = trigger;
    state.timer = setTimeout(() => trigger?.classList.add("is-pending"), spinnerDelay);
  }
  pendingForms.set(event.detail.xhr, state);
  form.setAttribute("aria-busy", "true");
  form.dispatchEvent(new CustomEvent("mampio:pending", { detail: true }));
});
document.addEventListener("htmx:afterRequest", (event) => {
  if (event.detail.successful) {
    const request = event.detail.requestConfig;
    clearError(requestKey(request), request.triggeringEvent?.timeStamp);
  }
  const state = pendingForms.get(event.detail.xhr);
  if (!state) return;
  state.controls?.forEach((control, index) => {
    control.disabled = state.disabled[index];
  });
  if (state.inert) state.inert.inert = false;
  clearTimeout(state.timer);
  state.trigger?.classList.remove("is-pending");
  state.form.removeAttribute("aria-busy");
  state.form.dispatchEvent(new CustomEvent("mampio:pending", { detail: false }));
  pendingForms.delete(event.detail.xhr);
});
function requestKey({ verb, path }) {
  return `${verb} ${path}`;
}
// A live search fails quietly while typing: the next key press asks again.
const quietTriggers = ["input", "search", "change"];
export const requestFailures = ["htmx:responseError", "htmx:sendError", "htmx:timeout"];
for (const name of requestFailures) {
  document.addEventListener(name, (event) => {
    const request = event.detail.requestConfig;
    const load = request.verb === "get";
    if (load && quietTriggers.includes(request.triggeringEvent?.type)) return;
    showError(load ? "load" : "save", requestKey(request));
  });
}
// Back and Forward load the page with a request of their own; htmx reports no event when the network fails.
document.addEventListener("htmx:historyCacheMiss", (event) => {
  const { xhr } = event.detail;
  xhr.addEventListener("loadend", () => {
    if (xhr.status < 200 || xhr.status >= 400) showError("load");
  });
});
function clearPrivateHistory() {
  try {
    localStorage.removeItem("htmx-history-cache");
  } catch {
    // Storage may be unavailable in restricted browser profiles.
  }
}
// Remove legacy snapshots on entry as well as when ending the session.
clearPrivateHistory();
// Until December 2026 api-token.js stored the last opened guide here for good, and the API documentation (Swagger UI)
// the token entered there, under "authorized". Removed on every page, because their owner may never open those two
// again.
try {
  localStorage.removeItem("mampio.apiClient");
  localStorage.removeItem("authorized");
} catch {
  // Storage may be unavailable in restricted browser profiles.
}
document.addEventListener("submit", (event) => {
  if (event.target.matches("[data-logout]")) clearPrivateHistory();
});
