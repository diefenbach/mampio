// Recipe page: the servings buttons count from the latest chosen servings, not from the value rendered into their
// link, so a fast second click before the first response arrives adds (or removes) one more serving.
document.addEventListener("htmx:configRequest", (event) => {
  const button = event.detail.elt;
  const control = button.closest?.(".servings-control");
  if (!control || !button.dataset.servingsStep) return;
  const servings = Math.min(
    Math.max(Number(control.dataset.servings) + Number(button.dataset.servingsStep), 1),
    100,
  );
  control.dataset.servings = String(servings);
  event.detail.path = `?servings=${servings}`;
});
