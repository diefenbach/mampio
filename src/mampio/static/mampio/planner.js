import { findSuggestions } from "./suggestions.js";

// Enhance the server-validated recipe selects with a keyboard-accessible autocomplete.
const recipeDataById = new Map(
  Object.entries(JSON.parse(document.getElementById("recipe-search-data").textContent)).map(
    ([id, recipe]) => [
      id,
      {
        title: recipe.text.toLocaleLowerCase(),
        description: recipe.description.toLocaleLowerCase(),
        ingredients: recipe.ingredients,
        pictureUrl: recipe.picture_url,
      },
    ],
  ),
);

// Mirrors services.search_recipes, the source of truth for recipe search: every word must appear in the title,
// the description or an ingredient name. Returns null for no match, else the ingredient names that
// matched words missing from the title (empty when the title alone explains the match).
function matchRecipe(recipe, terms) {
  const hits = [];
  for (const term of terms) {
    if (recipe.title.includes(term)) continue;
    const ingredients = recipe.ingredients.filter((name) =>
      name.toLocaleLowerCase().includes(term),
    );
    if (!ingredients.length && !recipe.description.includes(term)) return null;
    hits.push(...ingredients.filter((name) => !hits.includes(name)));
  }
  return hits;
}

// A meal row swapped in later can offer a recipe created after the page loaded; it is found by its title only.
function recipeDataFor(option) {
  return (
    recipeDataById.get(option.value) ?? {
      title: option.textContent.toLocaleLowerCase(),
      description: "",
      ingredients: [],
      pictureUrl: "",
    }
  );
}

function enhanceRecipeField(field) {
  const select = field.querySelector("select");
  const input = field.querySelector(".recipe-search");
  const list = field.querySelector(".recipe-suggestions");
  const placeholderPicture = list.dataset.placeholderPicture;
  const recipes = [...select.options].filter((option) => option.value);
  let active = -1;

  function close() {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    active = -1;
  }

  function choose(value) {
    select.value = value;
    input.value = select.selectedOptions[0].textContent;
    input.setCustomValidity("");
    input.focus();
    close();
    // In a meal row, choosing a recipe saves it at once (HTMX swaps the row).
    const form = field.closest(".planner-meal-add form");
    if (form) form.requestSubmit();
  }

  function show() {
    const terms = input.value.toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const ingredientHits = new Map();
    const matches = findSuggestions(recipes, (option) => {
      const hits = matchRecipe(recipeDataFor(option), terms);
      if (hits) ingredientHits.set(option.value, hits);
      return hits !== null;
    });
    active = -1;
    input.removeAttribute("aria-activedescendant");
    list.replaceChildren(
      ...matches.map((option, index) => {
        const item = document.createElement("li");
        item.setAttribute("role", "presentation");
        const button = document.createElement("button");
        button.type = "button";
        button.tabIndex = -1;
        button.id = `${input.id}-option-${index}`;
        button.className = "recipe-suggestion";
        button.setAttribute("role", "option");
        button.setAttribute("aria-selected", "false");
        const picture = document.createElement("img");
        picture.className = "recipe-suggestion-picture";
        picture.alt = "";
        picture.width = 96;
        picture.height = 96;
        picture.loading = "lazy";
        picture.addEventListener(
          "error",
          () => {
            picture.src = placeholderPicture;
          },
          { once: true },
        );
        picture.src = recipeDataFor(option).pictureUrl || placeholderPicture;
        const title = document.createElement("span");
        title.className = "recipe-suggestion-title";
        title.textContent = option.textContent;
        const hits = ingredientHits.get(option.value);
        if (hits.length) {
          const ingredients = document.createElement("small");
          ingredients.className = "recipe-suggestion-ingredients";
          ingredients.textContent = hits.join(", ");
          title.append(ingredients);
        }
        button.append(picture, title);
        button.addEventListener("mousedown", (event) => event.preventDefault());
        button.addEventListener("click", () => choose(option.value));
        item.append(button);
        return item;
      }),
    );
    list.hidden = matches.length === 0;
    input.setAttribute("aria-expanded", String(matches.length > 0));
  }

  input.value = select.value ? select.selectedOptions[0].textContent : "";
  input.required = true;
  input.hidden = false;
  select.required = false;
  select.hidden = true;
  field.querySelector(".recipe-select-label").hidden = true;
  input.addEventListener("focus", show);
  input.addEventListener("input", () => {
    select.value = "";
    input.setCustomValidity(input.dataset.selectionMessage);
    show();
  });
  input.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Escape") {
      close();
      return;
    }
    if (event.key === "Enter" && !list.hidden && active >= 0) {
      event.preventDefault();
      list.querySelectorAll("button")[active].click();
      return;
    }
    if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    if (list.hidden) show();
    const options = [...list.querySelectorAll("button")];
    if (!options.length) return;
    const direction = event.key === "ArrowDown" ? 1 : -1;
    active =
      active < 0
        ? direction === 1
          ? 0
          : options.length - 1
        : (active + direction + options.length) % options.length;
    options.forEach((option, index) =>
      option.setAttribute("aria-selected", String(index === active)),
    );
    input.setAttribute("aria-activedescendant", options[active].id);
    options[active].scrollIntoView({ block: "nearest" });
  });
  field.addEventListener("focusout", (event) => {
    if (!field.contains(event.relatedTarget)) close();
  });
}

const listModal = document.getElementById("planner-list-modal");
listModal.addEventListener("shown.bs.modal", () => {
  listModal.querySelector('select, input:not([type="hidden"])')?.focus();
});
if (listModal.dataset.openOnError === "true") {
  globalThis.bootstrap.Modal.getOrCreateInstance(listModal).show();
}

// Opening an empty meal's "+ Add" moves the focus straight into its recipe search and closes any other
// open one; Escape closes it again and returns the focus to its "+ Add".
function enhanceMealAdd(details) {
  details.querySelector(".planner-meal-save").hidden = true;
  details.addEventListener("toggle", () => {
    if (!details.open) return;
    document.querySelectorAll(".planner-meal-add[open]").forEach((other) => {
      if (other !== details) other.open = false;
    });
    details.querySelector(".recipe-search")?.focus();
  });
  details.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.isComposing) return;
    details.open = false;
    details.querySelector("summary").focus();
  });
}

// A click outside an open "+ Add" closes it, like cancelling.
document.addEventListener("click", (event) => {
  document.querySelectorAll(".planner-meal-add[open]").forEach((details) => {
    if (!details.contains(event.target)) details.open = false;
  });
});

// "9 of 21 meals planned" and its progress bar, counted from the rows so it follows every HTMX swap.
const summary = document.querySelector("[data-planner-summary]");
function updateSummary() {
  if (!summary) return;
  const total = document.querySelectorAll(".planner-meal").length;
  const planned = document.querySelectorAll(".planner-meal.is-planned").length;
  summary.querySelector(".planner-summary-text").textContent = summary.dataset.template
    .replace("__planned__", planned)
    .replace("__total__", total);
  summary.querySelector(".progress-bar").style.width = `${total ? (planned / total) * 100 : 0}%`;
  // Animate only later changes, not the first fill on page load.
  requestAnimationFrame(() => summary.classList.add("is-live"));
}

// A recipe picture that fails to load (e.g. a dead external URL) falls back to the placeholder.
function showPlaceholderOnError(picture) {
  const fallback = () => {
    picture.src = picture.dataset.placeholder;
  };
  if (picture.complete && picture.naturalWidth === 0 && picture.getAttribute("src")) fallback();
  else picture.addEventListener("error", fallback, { once: true });
}

// Runs for the page and again for every meal row HTMX swaps in.
globalThis.htmx.onLoad((root) => {
  const scope = root.querySelectorAll ? root : document;
  const select = (selector) => [
    ...(scope.matches?.(selector) ? [scope] : []),
    ...scope.querySelectorAll(selector),
  ];
  select(".recipe-field").forEach(enhanceRecipeField);
  select(".planner-meal-add").forEach(enhanceMealAdd);
  select(".planner-meal-picture").forEach(showPlaceholderOnError);
  updateSummary();
});
