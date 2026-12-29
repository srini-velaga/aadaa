export const APPEARANCES = ["system", "light", "dark"] as const;
export type Appearance = (typeof APPEARANCES)[number];

/** Only "light" or "dark" is ever kept here. Without it the device decides. */
const KEY = "aadaa-appearance";
const CHANGED = "aadaa-appearance-changed";

/**
 * Puts this browser's choice on the document, where globals.css reads it. It also runs as
 * text in the page, before anything is drawn, so it can use nothing from outside.
 */
function follow(key: string, changed: string) {
  const root = document.documentElement;
  function read() {
    try {
      const kept = localStorage.getItem(key);
      if (kept === "light" || kept === "dark") root.dataset.appearance = kept;
      else delete root.dataset.appearance;
    } catch {
      // A browser that blocks site data follows the device.
    }
    dispatchEvent(new Event(changed));
  }
  read();
  // Another tab chose, or the browser put this page away meanwhile.
  addEventListener("storage", (event) => {
    if (event.key === key || event.key === null) read();
  });
  addEventListener("pageshow", (event) => {
    if (event.persisted) read();
  });
}

export const followBeforeDrawing = `(${follow})("${KEY}","${CHANGED}")`;

export function currentAppearance(): Appearance {
  const { appearance } = document.documentElement.dataset;
  return appearance === "light" || appearance === "dark"
    ? appearance
    : "system";
}

export function chooseAppearance(next: Appearance) {
  const root = document.documentElement;
  if (next === "system") delete root.dataset.appearance;
  else root.dataset.appearance = next;
  try {
    if (next === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, next);
  } catch {
    // It then lasts until the page is loaded again.
  }
  dispatchEvent(new Event(CHANGED));
}

export function onAppearanceChange(listener: () => void) {
  addEventListener(CHANGED, listener);
  return () => removeEventListener(CHANGED, listener);
}
