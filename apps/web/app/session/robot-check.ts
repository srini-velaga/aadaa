import { currentAppearance } from "../appearance";

// Cloudflare allows its script only from its own address, never from a bundle.
const SCRIPT =
  "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

interface Turnstile {
  render: (
    place: Element,
    options: {
      sitekey: string;
      appearance: "interaction-only";
      size: "flexible";
      theme: "auto" | "light" | "dark";
      retry: "never";
      callback: (token: string) => void;
      "error-callback": () => boolean;
      "timeout-callback": () => void;
      "unsupported-callback": () => void;
      "before-interactive-callback": () => void;
    },
  ) => string;
  remove: (id: string) => void;
}

declare global {
  interface Window {
    turnstile?: Turnstile;
  }
}

/** The person opened another page meanwhile, so nothing went wrong. */
export class PageLeft extends Error {}

/** For the script to load, and then for an answer that needs nobody. */
const LIMIT_MS = 20_000;

let loading: Promise<Turnstile> | null = null;

/** Loads the script when somebody first signs in, and never before. */
function load(): Promise<Turnstile> {
  loading ??= new Promise<Turnstile>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.onload = () =>
      window.turnstile
        ? resolve(window.turnstile)
        : reject(new Error("No Turnstile"));
    script.onerror = () => reject(new Error("Not loaded"));
    // Some networks swallow the request without an error.
    setTimeout(() => reject(new Error("Too slow")), LIMIT_MS);
    document.head.append(script);
  }).catch((error) => {
    // So that the next try loads it again.
    loading = null;
    throw error;
  });
  return loading;
}

/**
 * Has Cloudflare check that a person signs in, and returns the token that Supabase wants
 * as proof. It works once. Mostly nothing is shown. Otherwise the question appears where
 * the page has `data-robot-check`, and `onAsked` runs. Rejects when the person opens
 * another page meanwhile, so that the buttons don't still wait when they come back.
 */
export async function robotCheck(
  siteKey: string,
  onAsked: () => void,
): Promise<string> {
  const place = document.createElement("div");
  document.querySelector("[data-robot-check]")?.append(place);
  const appearance = currentAppearance();
  let id: string | undefined;
  let watch: ReturnType<typeof setInterval> | undefined;
  let limit: ReturnType<typeof setTimeout> | undefined;
  const left = new Promise<never>((_, reject) => {
    watch = setInterval(() => {
      if (!place.isConnected) reject(new PageLeft("Page left"));
    }, 500);
  });
  try {
    const turnstile = await Promise.race([load(), left]);
    const answered = new Promise<string>((resolve, reject) => {
      // A content blocker can stop the check without an error.
      limit = setTimeout(() => reject(new Error("Too slow")), LIMIT_MS);
      id = turnstile.render(place, {
        sitekey: siteKey,
        appearance: "interaction-only",
        size: "flexible",
        theme: appearance === "system" ? "auto" : appearance,
        retry: "never",
        callback: resolve,
        "error-callback": () => {
          reject(new Error("Not checked"));
          return true;
        },
        "timeout-callback": () => reject(new Error("Not answered")),
        "unsupported-callback": () => reject(new Error("Not supported")),
        "before-interactive-callback": () => {
          clearTimeout(limit);
          place.className = "mb-5";
          onAsked();
          // The button for another code is far below on a phone.
          place.scrollIntoView({ block: "center" });
        },
      });
    });
    return await Promise.race([answered, left]);
  } finally {
    clearInterval(watch);
    clearTimeout(limit);
    if (id) window.turnstile?.remove(id);
    place.remove();
  }
}
