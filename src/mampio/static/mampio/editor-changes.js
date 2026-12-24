// Editors: Save stays quiet and disabled until something changed, then turns primary; Cancel becomes
// Discard and resets the editor. Leaving with changes asks (beforeunload in editor.js,
// the back link here). Cancel only shows as Discard while there are changes, so no action button leaves the page.
// Without JavaScript the buttons work as plain Save and Cancel.
import { markEditorClean, setEditorDirty } from "./editor.js";

const FORMS =
  "#article-editor-form, #department-editor-form, #recipe-editor-form, #list-editor-form, #recipe-create-form, #list-create-form";

// A field differs from what the server rendered (its default value), so typing right after an HTMX swap counts too.
const fieldChanged = (field) => {
  if (field.type === "checkbox" || field.type === "radio")
    return field.checked !== field.defaultChecked;
  if (field.type === "file") return field.files.length > 0;
  if (field.tagName === "SELECT")
    return [...field.options].some((option) => option.selected !== option.defaultSelected);
  return field.value !== field.defaultValue;
};
const fields = (root) => [...root.querySelectorAll("input, select, textarea")];
// Every field outside the rows (list or recipe details, image).
const detailsChanged = (form) =>
  fields(form)
    .filter(
      (field) =>
        field.name && field.name !== "csrfmiddlewaretoken" && !field.name.endsWith("_FORMS"),
    )
    .filter((field) => !field.closest(".editor-line, template"))
    .some(fieldChanged);
const rowChanged = (row) =>
  fields(row)
    .filter((field) => !field.name.endsWith("-ORDER") && !field.name.endsWith("-id"))
    .some(fieldChanged);

function controls(form) {
  const submits = [
    ...document.querySelectorAll(`button[type="submit"][form="${form.id}"]`),
    ...form.querySelectorAll('button[type="submit"]'),
  ];
  const cancels = [...document.querySelectorAll("[data-editor-cancel]")].filter(
    (link) => !link.classList.contains("list-back-button"),
  );
  return { submits, cancels };
}

function labelNode(element) {
  const span = element.querySelector("span:not(.visually-hidden)");
  if (span) return span;
  return [...element.childNodes]
    .reverse()
    .find((node) => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
}

function bindEditorChanges() {
  const form = document.querySelector(FORMS);
  const strings = document.querySelector("[data-editor-changes]");
  if (!form || !strings || form.dataset.changesReady) return;
  form.dataset.changesReady = "true";
  const rows = () => [...form.querySelectorAll("[data-editor-rows] > .editor-line")];
  const initialRows = new Set(rows());
  const initialOrder = rows();
  // A form that came back with errors holds the user's unsaved draft.
  const draft = form.dataset.bound === "true";
  const { submits, cancels } = controls(form);
  // Cancel only shows while there are changes, so it is always Discard.
  for (const link of cancels) {
    const label = labelNode(link);
    if (label) label.textContent = ` ${strings.dataset.discard}`;
    if (link.hasAttribute("aria-label")) link.setAttribute("aria-label", strings.dataset.discard);
    link.setAttribute("data-editor-discard", "");
  }

  function hasChanges() {
    if (draft || detailsChanged(form)) return true;
    const current = rows();
    if (current.some((row) => !initialRows.has(row) && !row.hidden)) return true;
    const kept = current.filter((row) => initialRows.has(row));
    return kept.some((row, index) => row.hidden || rowChanged(row) || row !== initialOrder[index]);
  }

  function update() {
    const changed = hasChanges();
    setEditorDirty(form, changed);
    form.classList.toggle("has-changes", changed);
    for (const button of submits) {
      button.disabled = !changed;
      button.classList.toggle("btn-primary", changed);
      button.classList.toggle("btn-outline-secondary", !changed);
    }
    // Without changes there is nothing to discard; the back link above leaves the page.
    for (const link of cancels) link.hidden = !changed;
  }

  // A plain (non-HTMX) form leaves the page on submit; that must not ask about unsaved changes.
  form.addEventListener("submit", () => {
    if (!form.hasAttribute("hx-post")) setEditorDirty(form, false);
  });
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  // The side bar's buttons sit outside the form. main goes away with the form, and this listener with it.
  form.closest("main").addEventListener("click", (event) => {
    if (event.target.closest("[data-editor-add], [data-editor-add-proxy], .editor-line button"))
      setTimeout(update);
  });
  form.addEventListener("mampio:reordered", update);
  update();
}

// Discard resets the editor in place; the back link asks before it throws changes away.
window.addEventListener(
  "click",
  (event) => {
    const form = document.querySelector(FORMS);
    if (!form?.classList.contains("has-changes")) return;
    const discard = event.target.closest?.("[data-editor-discard]");
    const back = event.target.closest?.(".list-back-button[data-editor-cancel]");
    if (discard) {
      event.preventDefault();
      event.stopImmediatePropagation();
      // Sent from the Discard control ([data-editor-cancel]), so mampio.js locks the editor until the fresh one arrives.
      globalThis.htmx.ajax("GET", window.location.href, {
        source: discard,
        target: "main",
        select: "main",
        swap: "outerHTML",
      });
    } else if (back) {
      if (window.confirm(form.dataset.discardMessage)) {
        markEditorClean(form);
        return;
      }
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  },
  true,
);

document.addEventListener("htmx:load", bindEditorChanges);
bindEditorChanges();
