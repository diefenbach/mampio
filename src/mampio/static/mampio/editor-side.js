// Editor side bar: each "Add" button there clicks the editor's own add button for its formset
// prefix and mirrors that button's disabled state.
function bindSideAdd() {
  for (const proxy of document.querySelectorAll("[data-editor-add-proxy]")) {
    const add = document.querySelector(
      `[data-editor-lines="${proxy.dataset.editorAddProxy}"] [data-editor-add]`,
    );
    if (!add || proxy.dataset.ready) continue;
    proxy.dataset.ready = "true";
    const sync = () => {
      proxy.disabled = add.disabled;
    };
    proxy.addEventListener("click", () => add.click());
    new MutationObserver(sync).observe(add, { attributes: true, attributeFilter: ["disabled"] });
    sync();
  }
}

document.addEventListener("htmx:load", bindSideAdd);
bindSideAdd();
