import { copyText } from "./clipboard.js";

// Recipe page, share dialog: copy the public link, or open the phone's share sheet where the browser has one.
function linkField(element) {
  return element.closest("#share-panel").querySelector("[data-share-url]");
}

async function copyLink(button) {
  const field = linkField(button);
  await copyText(button, field.value, field);
}

document.addEventListener("click", async (event) => {
  const copy = event.target.closest("[data-share-copy]");
  if (copy) {
    await copyLink(copy);
    return;
  }
  const native = event.target.closest("[data-share-native]");
  if (!native) return;
  try {
    await navigator.share({
      title: native.dataset.shareTitle,
      text: native.dataset.shareText,
      url: linkField(native).value,
    });
  } catch (error) {
    if (error.name !== "AbortError")
      await copyLink(native.closest("#share-panel").querySelector("[data-share-copy]"));
  }
});

globalThis.htmx?.onLoad((element) => {
  if (!navigator.share) return;
  for (const button of element.querySelectorAll?.("[data-share-native]") ?? [])
    button.hidden = false;
});
