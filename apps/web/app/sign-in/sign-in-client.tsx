"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { lastDeletion, shownDeletion } from "../(shell)/settings/deletion";
import { Authenticators } from "../components/auth/authenticators";
import { Passkeys } from "../components/auth/passkeys";
import { TILE_CLASS } from "../components/transactions/transactions.styles";
import type { SignInConfig } from "../session/config";
import { supportsPasskeys } from "../session/device";
import { InactivityWarning } from "../session/inactivity-warning";
import { useSession } from "../session/use-session";
import SignInSteps from "./sign-in-steps";

/** Signing in from the homepage, and the account page of someone who is signed in. */
export function SignInClient({ config }: { config: SignInConfig }) {
  const router = useRouter();
  const { snapshot, session } = useSession(config);
  const step = snapshot.flow?.step;
  const [lastStep, setLastStep] = useState(step);
  const [entering, setEntering] = useState(false);
  if (step !== lastStep) {
    setLastStep(step);
    // A first setup ends here instead, where a backup can be added at once.
    setEntering(
      step === "authenticated" &&
        (lastStep === "mfa_challenge" ||
          (lastStep === "signed_out" && session?.usedCodes() === false)),
    );
  }
  useEffect(() => {
    if (entering) router.replace("/overview");
  }, [entering, router]);

  function leave() {
    // Settings says what is known about a deletion they asked for.
    router.push(shownDeletion(lastDeletion()) ? "/settings" : "/");
  }

  if (entering)
    return (
      <p role="status" className={TILE_CLASS}>
        Opening Overview…
      </p>
    );
  return (
    <>
      <SignInSteps config={config} onSignedOut={leave} />
      {session && snapshot.sessionId ? (
        <>
          {config.passkeys ? (
            <Passkeys
              key={`passkeys-${snapshot.sessionId}`}
              session={session}
              supported={supportsPasskeys()}
            />
          ) : null}
          <Authenticators
            key={snapshot.sessionId}
            actions={session.authenticators}
          />
          <InactivityWarning
            signOutAt={snapshot.signOutAt}
            onStay={session.stay}
          />
          <p className="mt-5 text-center text-sm">
            <Link
              href="/overview"
              className="inline-flex min-h-11 items-center rounded-full bg-ink px-6 font-semibold text-white transition-colors hover:bg-action focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            >
              Go to Overview
            </Link>
          </p>
        </>
      ) : null}
    </>
  );
}
