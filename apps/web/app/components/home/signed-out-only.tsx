"use client";

import { useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore, type ReactNode } from "react";
import { SESSION_KEY } from "../../session/snapshot";

const APP = "/overview";

/**
 * Whether this tab has a finished sign-in. The app checks what it is worth. Also runs
 * as text in the page, so it can use nothing from outside.
 */
function isSignedIn(key: string) {
  try {
    const { access_token } = JSON.parse(sessionStorage.getItem(key) ?? "{}");
    const payload = access_token.split(".")[1];
    const text = atob(payload.replace(/-/g, "+").replace(/_/g, "/"));
    return JSON.parse(text).aal === "aal2";
  } catch {
    return false;
  }
}

// The server can't know who is signed in, because sessions stay in the browser tab.
// This runs before the browser draws anything below it.
const leaveBeforeDrawing = `if((${isSignedIn})("${SESSION_KEY}")){document.documentElement.style.visibility="hidden";location.replace("${APP}")}`;

/** The browser can bring back this page from before someone signed in. */
function subscribe(listener: () => void) {
  window.addEventListener("pageshow", listener);
  return () => window.removeEventListener("pageshow", listener);
}

/** Sends someone who is signed in to the app instead. */
export function SignedOutOnly({ children }: { children: ReactNode }) {
  const router = useRouter();
  const leaving = useSyncExternalStore(
    subscribe,
    () => isSignedIn(SESSION_KEY),
    () => false,
  );
  useEffect(() => {
    if (leaving) router.replace(APP);
  }, [leaving, router]);
  // The script above hides the document, which the next page may still use.
  useEffect(
    () => () => {
      document.documentElement.style.visibility = "";
    },
    [],
  );
  if (leaving) return null;
  return (
    <>
      <script
        // The server and the browser can print the function differently.
        suppressHydrationWarning
        dangerouslySetInnerHTML={{ __html: leaveBeforeDrawing }}
      />
      {children}
    </>
  );
}
