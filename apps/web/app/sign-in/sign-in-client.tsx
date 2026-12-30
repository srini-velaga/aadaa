"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { TILE_CLASS } from "../components/transactions/transactions.styles";
import type { SignInConfig } from "../session/config";
import { InactivityWarning } from "../session/inactivity-warning";
import { useSession } from "../session/use-session";
import SignInSteps from "./sign-in-steps";

/** Signing in from the homepage. Someone who is signed in goes on to Overview. */
export function SignInClient({ config }: { config: SignInConfig }) {
  const router = useRouter();
  const { snapshot, session } = useSession(config);
  const step = snapshot.flow?.step;
  const [enteredCode, setEnteredCode] = useState(false);
  if (step === "mfa_challenge" && !enteredCode) setEnteredCode(true);
  if (step === "signed_out" && enteredCode) setEnteredCode(false);
  // A first setup ends here instead. Before they are let in, every other page would
  // end their session.
  const entering =
    step === "authenticated" && (enteredCode || !session?.hasJustSetUp());
  useEffect(() => {
    if (entering) router.replace("/overview");
  }, [entering, router]);

  const onPage = useRef(false);
  useEffect(() => {
    onPage.current = true;
    return () => {
      onPage.current = false;
      // Later, because React takes a page away and puts it back while developing.
      queueMicrotask(() => {
        if (!onPage.current) session?.forgetSignOut();
      });
    };
  }, [session]);

  if (entering)
    return (
      <>
        <h1 className="sr-only">Sign in</h1>
        <p role="status" className={TILE_CLASS}>
          Opening Overview…
        </p>
      </>
    );
  return (
    <>
      <SignInSteps config={config} />
      {session && snapshot.sessionId ? (
        <InactivityWarning
          signOutAt={snapshot.signOutAt}
          onStay={session.stay}
        />
      ) : null}
    </>
  );
}
