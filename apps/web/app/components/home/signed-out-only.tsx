"use client";

import { useRouter } from "next/navigation";
import { useEffect, useSyncExternalStore, type ReactNode } from "react";
import type { SignInConfig } from "../../session/config";
import { endStoredSession } from "../../session/use-session";
import {
  ACTIVITY_KEY,
  IDLE_LIMIT_MS,
  SESSION_KEY,
} from "../../session/snapshot";

const APP = "/overview";

/**
 * Whether this browser has a finished sign-in that was used recently enough. The app
 * checks what it is worth. Also runs as text in the page, so it can use nothing from
 * outside.
 */
function isSignedIn(key: string, activityKey: string, limit: number) {
  try {
    const ago = Date.now() - Number(localStorage.getItem(activityKey));
    if (!(ago > -60_000 && ago < limit)) return false;
    const { access_token } = JSON.parse(localStorage.getItem(key) ?? "{}");
    const payload = access_token.split(".")[1];
    const text = atob(payload.replace(/-/g, "+").replace(/_/g, "/"));
    const { aal, amr } = JSON.parse(text);
    const byPasskey = (step: { method: string }) => step.method === "passkey";
    return aal === "aal2" || amr.some(byPasskey);
  } catch {
    return false;
  }
}

// The server can't know who is signed in, because sessions stay in the browser.
// This runs before the browser draws anything below it.
const leaveBeforeDrawing = `if((${isSignedIn})("${SESSION_KEY}","${ACTIVITY_KEY}",${IDLE_LIMIT_MS})){document.documentElement.style.visibility="hidden";location.replace("${APP}")}`;

/**
 * Someone can sign in while this page is open in another tab, or put away by the
 * browser, which brings it back as it was.
 */
function subscribe(listener: () => void) {
  window.addEventListener("storage", listener);
  window.addEventListener("pageshow", listener);
  return () => {
    window.removeEventListener("storage", listener);
    window.removeEventListener("pageshow", listener);
  };
}

/** Sends someone who is signed in to the app instead. */
export function SignedOutOnly({
  config: { issuer, publishableKey, turnstileSiteKey },
  nonce,
  children,
}: {
  config: SignInConfig;
  nonce?: string;
  children: ReactNode;
}) {
  const router = useRouter();
  const leaving = useSyncExternalStore(
    subscribe,
    () => isSignedIn(SESSION_KEY, ACTIVITY_KEY, IDLE_LIMIT_MS),
    () => false,
  );
  useEffect(() => {
    if (leaving) router.replace(APP);
  }, [leaving, router]);
  useEffect(() => {
    try {
      if (!leaving && localStorage.getItem(SESSION_KEY) !== null)
        endStoredSession({ issuer, publishableKey, turnstileSiteKey });
    } catch {
      // A browser that blocks site data has stored nothing.
    }
  }, [leaving, issuer, publishableKey, turnstileSiteKey]);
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
        nonce={nonce}
        // The server and the browser can print the function differently.
        suppressHydrationWarning
        dangerouslySetInnerHTML={{ __html: leaveBeforeDrawing }}
      />
      {children}
    </>
  );
}
