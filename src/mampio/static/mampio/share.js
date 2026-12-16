// Recipe page, share dialog: copy the public link, or open the phone's share sheet where the browser has one.
function linkOf(element) {
  return element.closest("#share-panel")?.querySelector("[data-share-url]")?.value ?? "";
}

async function copyLink(button) {
  const url = linkOf(button);
  const label = button.querySelector("[data-share-copy-label]");
  try {
    await navigator.clipboard.writeText(url);
  } catch {
    const input = button.closest("#share-panel").querySelector("[data-share-url]");
    input.select();
    document.execCommand("copy");
  }
  label.textContent = button.dataset.copiedLabel ?? "✓";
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
      url: linkOf(native),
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
