"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { lazy, Suspense, useEffect, useRef, type ReactNode } from "react";
import { AfterDeletion } from "../(shell)/settings/after-deletion";
import { shownDeletion, useDeletion } from "../(shell)/settings/deletion";
import { PublicFrame } from "../components/public-frame";
import { Retry } from "../components/report";
import { AppShell } from "../components/shell/app-shell";
import { payment, quarter, dropBank } from "../(shell)/accounts/handover";
import { dropHandOver } from "../(shell)/transactions/handover";
import type { SignInConfig } from "./config";
import { InactivityWarning } from "./inactivity-warning";
import { PasskeyOffer } from "./passkey-offer";
import { recordPage } from "./record-page";
import { SessionLink } from "./session-link";
import { SessionStatus } from "./session-status";
import { useSession } from "./use-session";

function NotLoaded() {
  return <Retry name="Sign-in" retry={() => window.location.reload()} />;
}

// Loaded only where people sign in, so the demo never gets the forms.
const SignInSteps = lazy(() =>
  import("../sign-in/sign-in-steps").catch(() => ({ default: NotLoaded })),
);

function SignedOut({ config }: { config: SignInConfig }) {
  const deletion = shownDeletion(useDeletion());
  if (deletion)
    return (
      <PublicFrame
        title="Your account"
        link={
          <Link
            href="/sign-in"
            className="inline-flex min-h-11 items-center rounded-full px-4 font-medium hover:bg-soft focus-visible:outline-2 focus-visible:outline-ink"
          >
            Sign in
          </Link>
        }
      >
        {/* The key moves the focus to each new heading. */}
        <AfterDeletion key={deletion} state={deletion} />
      </PublicFrame>
    );
  return (
    <PublicFrame title="Sign in">
      <Suspense fallback={<SessionStatus error={null} />}>
        <SignInSteps config={config} />
      </Suspense>
    </PublicFrame>
  );
}

/**
 * The app around a page, or the sign-in step in its place. The address stays the same,
 * so signing in opens the page that was asked for and no address is passed along.
 */
export function PrivateShell({
  config,
  children,
}: {
  config: SignInConfig;
  children: ReactNode;
}) {
  const { snapshot, session } = useSession(config);
  const pathname = usePathname();
  useEffect(() => {
    if (pathname !== "/transactions") dropHandOver();
    if (pathname !== "/accounts") {
      dropBank();
      quarter.drop();
    }
    if (pathname !== "/overview/recurring") payment.drop();
  }, [pathname]);
  const signedIn = snapshot.sessionId !== null;
  const signedOut = !signedIn && (snapshot.flow ?? snapshot.error) !== null;
  // Also for someone who comes from the sign-in page, whose form is gone too.
  const moveFocus = useRef(signedIn);
  const wasSignedIn = useRef(false);
  useEffect(() => {
    const main = document.getElementById("main-content");
    if (signedIn && moveFocus.current) main?.focus();
    // The page that had the focus is gone, unless a notice has taken it.
    if (signedOut && wasSignedIn.current && !main?.matches(":focus-within"))
      main?.focus();
    moveFocus.current = signedOut;
    wasSignedIn.current = signedIn;
  }, [signedIn, signedOut]);
  useEffect(() => {
    if (signedIn && session) return recordPage(session, pathname);
  }, [signedIn, session, pathname]);
  if (signedOut) return <SignedOut config={config} />;
  return (
    <AppShell session={<SessionLink />} hideMenu={!signedIn}>
      {config.passkeys && signedIn && session ? (
        <PasskeyOffer key={snapshot.sessionId} session={session} />
      ) : null}
      {children}
      <InactivityWarning
        signOutAt={snapshot.signOutAt}
        onStay={() => session?.stay()}
      />
    </AppShell>
  );
}
