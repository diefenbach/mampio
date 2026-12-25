// Recipe image drop zone: a dropped or chosen file goes into the real file input, so the normal form submit uploads
// it; a preview shows the new image with a Remove button. Delegated on document, so it survives htmx swaps.

const zoneSelector = "[data-image-drop]";
const previews = new WeakMap();

function enhance() {
  document.querySelectorAll(zoneSelector).forEach((zone) => zone.classList.add("is-enhanced"));
}

function showPreview(zone, file) {
  const preview = zone.querySelector("[data-image-preview]");
  URL.revokeObjectURL(previews.get(zone) ?? "");
  if (!file) {
    previews.delete(zone);
    preview.hidden = true;
    zone.classList.remove("has-preview");
    return;
  }
  const url = URL.createObjectURL(file);
  previews.set(zone, url);
  preview.querySelector("[data-image-preview-img]").src = url;
  preview.querySelector("[data-image-preview-name]").textContent = file.name;
  preview.hidden = false;
  zone.classList.add("has-preview");
  const clear = zone.querySelector('input[type="checkbox"][name$="-clear"]');
  if (clear) clear.checked = false;
}

document.addEventListener("change", (event) => {
  const input = event.target.closest(`${zoneSelector} input[type="file"]`);
  if (input) showPreview(input.closest(zoneSelector), input.files[0]);
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-image-preview-remove]");
  if (!button) return;
  const zone = button.closest(zoneSelector);
  const input = zone.querySelector('input[type="file"]');
  input.value = "";
  input.dispatchEvent(new Event("change", { bubbles: true }));
  input.focus();
});

for (const name of ["dragenter", "dragover"]) {
  document.addEventListener(name, (event) => {
    const zone = event.target.closest?.(zoneSelector);
    if (!zone || !event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    zone.classList.add("is-dragover");
  });
}

document.addEventListener("dragleave", (event) => {
  const zone = event.target.closest?.(zoneSelector);
  if (zone && !zone.contains(event.relatedTarget)) zone.classList.remove("is-dragover");
});

document.addEventListener("drop", (event) => {
  const zone = event.target.closest?.(zoneSelector);
  if (!zone) return;
  event.preventDefault();
  zone.classList.remove("is-dragover");
  const file = [...(event.dataTransfer?.files ?? [])].find((item) =>
    item.type.startsWith("image/"),
  );
  if (!file) return;
  const input = zone.querySelector('input[type="file"]');
  const transfer = new DataTransfer();
  transfer.items.add(file);
  input.files = transfer.files;
  input.dispatchEvent(new Event("change", { bubbles: true }));
});

// A swap removes the zone with its preview; release the file the preview URL holds in memory.
document.addEventListener("htmx:beforeCleanupElement", (event) => {
  if (previews.has(event.target)) URL.revokeObjectURL(previews.get(event.target));
});

document.addEventListener("htmx:load", enhance);
enhance();
