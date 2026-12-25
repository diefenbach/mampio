const boundActions = new WeakSet();

function bindRecipeActions() {
  for (const id of ["add-to-planner-modal", "add-to-list-modal"]) {
    const modal = document.getElementById(id);
    if (!modal || boundActions.has(modal)) continue;
    boundActions.add(modal);
    function selectRecipe(event) {
      const trigger = event.relatedTarget;
      const action = trigger?.dataset.recipeAction;
      if (!action) return;
      const form = modal.querySelector("form");
      form.reset();
      form.setAttribute("action", action);
      modal.querySelector("[data-recipe-title]").textContent = trigger.dataset.recipeTitle;
      form.querySelector('button[type="submit"]').disabled = false;
    }
    modal.addEventListener("show.bs.modal", selectRecipe);
    modal.addEventListener("shown.bs.modal", (event) => {
      if (modal.querySelector('button[type="submit"]').disabled) selectRecipe(event);
      modal.querySelector('input:not([type="hidden"]), select')?.focus();
    });
    if (modal.dataset.openOnError === "true") {
      globalThis.bootstrap.Modal.getOrCreateInstance(modal).show();
    }
  }
}

// A live search that returns the same recipes keeps the current cards instead of replacing them;
// only the URL follows the query. CSRF tokens differ per response, so they are ignored.
let lastResults = null;
document.addEventListener("htmx:beforeSwap", (event) => {
  if (event.detail.target?.id !== "recipe-results") return;
  const results = event.detail.serverResponse.replace(
    /name="csrfmiddlewaretoken" value="[^"]*"/g,
    "",
  );
  if (results === lastResults) {
    event.detail.shouldSwap = false;
    history.replaceState(history.state, "", event.detail.xhr.responseURL);
  }
  lastResults = results;
});
// Back and Forward put other cards on the page, so the next response must not be compared with the old ones.
document.addEventListener("htmx:historyRestore", () => {
  lastResults = null;
});

document.addEventListener("htmx:load", bindRecipeActions);
document.addEventListener("htmx:historyRestore", bindRecipeActions);
bindRecipeActions();
