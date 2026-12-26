import { copyText } from "./clipboard.js";
import { requestFailures } from "./mampio.js";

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

// The box "Share with the picture" shows what is stored: a change that was not saved goes back.
for (const name of requestFailures) {
  document.addEventListener(name, (event) => {
    if (event.detail.elt.matches("[data-share-picture]")) event.detail.elt.reset();
  });
}

globalThis.htmx?.onLoad((element) => {
  if (!navigator.share) return;
  for (const button of element.querySelectorAll?.("[data-share-native]") ?? [])
    button.hidden = false;
});
