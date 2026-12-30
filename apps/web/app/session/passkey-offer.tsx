"use client";

import Link from "next/link";
import { useState } from "react";
import { openSection } from "../(shell)/settings/section";
import {
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../components/transactions/transactions.styles";
import { supportsPasskeys } from "./device";
import { doNotAsk, wasAsked } from "./passkeys";
import type { Session } from "./session";

/** Once in each browser, for someone who had to enter both codes. */
export function PasskeyOffer({ session }: { session: Session }) {
  const [shown, setShown] = useState(
    () =>
      supportsPasskeys() &&
      session.usedCodes() &&
      !session.hasJustSetUp() &&
      !wasAsked(),
  );
  if (!shown) return null;
  function close() {
    doNotAsk();
    setShown(false);
    // The button that had the focus is gone.
    document.getElementById("main-content")?.focus();
  }
  return (
    <section
      aria-label="Skip the codes next time"
      className={`${TILE_CLASS} mb-4 flex flex-wrap items-center justify-between gap-4 text-ink`}
    >
      <div className="min-w-0 flex-1 basis-60">
        <h2 className="text-lg font-bold tracking-tight">
          Skip the codes next time
        </h2>
        <p className="mt-1 text-sm leading-6 text-muted">
          Sign in with your face, your fingerprint or your device’s PIN.
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Link
          href="/settings#sign-in-methods"
          onClick={(event) => {
            close();
            // On Settings itself, following the link would only change the address.
            if (openSection("sign-in-methods")) event.preventDefault();
          }}
          className={PRIMARY_BUTTON_CLASS}
        >
          Set up a passkey
        </Link>
        <button
          type="button"
          onClick={close}
          className={SECONDARY_BUTTON_CLASS}
        >
          Not now
        </button>
      </div>
    </section>
  );
}
