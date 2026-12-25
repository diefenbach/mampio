import { showError } from "./mampio.js";

// Copy text and confirm it on the button for a moment (data-copied swaps its labels through CSS). When the browser
// blocks the clipboard, select the text in the given element, try the old copy command, and otherwise say so.
export async function copyText(button, text, element) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    if (element instanceof HTMLInputElement) element.select();
    else if (element) getSelection().selectAllChildren(element);
    if (!element || !document.execCommand("copy")) {
      showError("copy");
      return;
    }
  }
  button.setAttribute("data-copied", "");
  setTimeout(() => button.removeAttribute("data-copied"), 1500);
}
