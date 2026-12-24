// Cooking mode: keep the screen on, move through the step carousel with buttons and arrow keys, keep the
// buttons and the URL in step with the visible card, strike through ingredients. Swiping is native scroll snapping.

let wakeLock = null;

async function keepScreenOn() {
  if (!("wakeLock" in navigator) || document.visibilityState !== "visible") return;
  try {
    wakeLock = await navigator.wakeLock.request("screen");
  } catch {
    // Denied (battery saver, no permission): cooking works without it.
  }
}

keepScreenOn();
document.addEventListener("visibilitychange", () => {
  if (!wakeLock || wakeLock.released) keepScreenOn();
});

const track = document.querySelector("[data-cook-track]");
if (track) {
  const cards = Array.from(track.children);
  const previous = document.querySelector("[data-cook-prev]");
  const next = document.querySelector("[data-cook-next]");
  const done = document.querySelector("[data-cook-done]");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  // The step the track rests on or is scrolling to, so that quick clicks and key presses add up.
  let target = Number(track.dataset.cookStart);

  const visibleStep = () => {
    const distances = cards.map((card) => Math.abs(card.offsetLeft - track.scrollLeft));
    return distances.indexOf(Math.min(...distances)) + 1;
  };

  const showStep = (number, smooth) => {
    target = Math.min(Math.max(number, 1), cards.length);
    track.scrollTo({
      left: cards[target - 1].offsetLeft,
      behavior: smooth && !reducedMotion.matches ? "smooth" : "instant",
    });
  };

  // A link to a step, or a disabled button at either end of the recipe.
  const pointTo = (link, number) => {
    const enabled = number >= 1 && number <= cards.length;
    link.classList.toggle("disabled", !enabled);
    if (enabled) {
      link.href = `?step=${number}#step-${number}`;
      link.removeAttribute("aria-disabled");
      link.removeAttribute("tabindex");
    } else {
      link.removeAttribute("href");
      link.setAttribute("aria-disabled", "true");
      link.setAttribute("tabindex", "-1");
    }
  };

  const sync = () => {
    target = visibleStep(); // A swipe moves the track without setting the target.
    pointTo(previous, target - 1);
    pointTo(next, target + 1);
    done.hidden = target < cards.length;
    history.replaceState(null, "", `?step=${target}`);
  };

  showStep(target, false);
  if ("onscrollend" in window) {
    track.addEventListener("scrollend", sync);
  } else {
    let timer;
    track.addEventListener("scroll", () => {
      clearTimeout(timer);
      timer = setTimeout(sync, 120);
    });
  }

  previous.addEventListener("click", (event) => {
    event.preventDefault();
    showStep(target - 1, true);
  });
  next.addEventListener("click", (event) => {
    event.preventDefault();
    showStep(target + 1, true);
  });
  document.addEventListener("keydown", (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      showStep(target - 1, true);
    }
    if (event.key === "ArrowRight") {
      event.preventDefault();
      showStep(target + 1, true);
    }
    // The Done key (D in English, F in German, from the button) only works while Done is shown, on the last step.
    if (
      !done.hidden &&
      !event.shiftKey &&
      event.key.toLowerCase() === done.dataset.cookShortcut.toLowerCase()
    ) {
      event.preventDefault();
      window.location.assign(done.href);
    }
  });
}

document.addEventListener("click", (event) => {
  const ingredient = event.target.closest("[data-cook-ingredient]");
  if (!ingredient) return;
  // The same ingredient sits in the list at the top and in the steps that need it: strike all of them.
  const pressed = String(ingredient.getAttribute("aria-pressed") !== "true");
  const index = ingredient.dataset.cookIngredient;
  for (const same of document.querySelectorAll(`[data-cook-ingredient="${index}"]`)) {
    same.setAttribute("aria-pressed", pressed);
  }
});

// Escape leaves the cooking mode, like the close button.
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || event.altKey || event.ctrlKey || event.metaKey) return;
  const close = document.querySelector("[data-cook-close]");
  if (!close) return;
  // Without preventDefault, Chrome hands the unhandled Escape to its own "stop loading" shortcut, which cancels
  // the navigation that was just started, so it took several presses to leave.
  event.preventDefault();
  window.location.assign(close.href);
});
