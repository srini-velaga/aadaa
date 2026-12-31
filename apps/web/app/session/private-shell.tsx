"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { AfterDeletion } from "../(shell)/settings/after-deletion";
import {
  type ShownDeletion,
  shownDeletion,
  useDeletion,
} from "../(shell)/settings/deletion";
import { SignInFrame } from "../components/auth/sign-in-frame";
import { PublicFrame } from "../components/public-frame";
import { Retry } from "../components/report";
import { TILE_CLASS } from "../components/transactions/transactions.styles";
import { AppShell } from "../components/shell/app-shell";
import {
  dropBank,
  investment,
  payment,
  quarter,
} from "../(shell)/accounts/handover";
import { dropHandOver } from "../(shell)/transactions/handover";
import type { SignInConfig } from "./config";
import { InactivityWarning } from "./inactivity-warning";
import { PasskeyOffer } from "./passkey-offer";
import { recordPage } from "./record-page";
import { SessionStatus } from "./session-status";
import { SignOutFailed } from "./sign-out-failed";
import { useSession } from "./use-session";

function NotLoaded({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  // Reloading would lose what is needed to try a sign-out again.
  return (
    <>
      <h1 className="sr-only">Sign in</h1>
      {session && snapshot.error?.canRetry ? (
        <SignOutFailed
          message={snapshot.error.message}
          retry={() => void session.retry()}
        />
      ) : (
        <Retry name="Sign-in" retry={() => window.location.reload()} />
      )}
    </>
  );
}

// Loaded only where people sign in, so the demo never gets the forms.
const loadSignInSteps = () => import("../sign-in/sign-in-steps");
const SignInSteps = lazy(() =>
  loadSignInSteps().catch(() => ({ default: NotLoaded })),
);

function SignedOut({
  config,
  deletion,
  failure,
  leaving,
}: {
  config: SignInConfig;
  deletion: ShownDeletion | null;
  /** Why a sign-out that began here was not confirmed. */
  failure: ReactNode;
  /** While a sign-out that began here is on its way, there is nothing to sign in to. */
  leaving: boolean;
}) {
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
        {failure}
        {/* The key moves the focus to each new heading. */}
        <AfterDeletion key={deletion} state={deletion} />
      </PublicFrame>
    );
  return (
    <SignInFrame>
      {leaving ? (
        <>
          <h1 className="sr-only">Sign in</h1>
          <p role="status" className={TILE_CLASS}>
            Signing out…
          </p>
        </>
      ) : (
        <Suspense
          fallback={
            <>
              <h1 className="sr-only">Sign in</h1>
              <SessionStatus error={null} />
            </>
          }
        >
          <SignInSteps config={config} />
        </Suspense>
      )}
    </SignInFrame>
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
  const router = useRouter();
  const [leaving, setLeaving] = useState(false);
  function signOut() {
    // The menu is gone at once, but a second press can still be on its way.
    if (!session?.getSnapshot().sessionId) return;
    setLeaving(true);
    // They offer the retry, and a connection that fails now could not load them then.
    loadSignInSteps().catch(() => {});
    void session.signOut();
  }
  const confirmed =
    snapshot.flow?.step === "signed_out" &&
    snapshot.flow.reason === "user_signed_out";
  const deletion = shownDeletion(useDeletion());
  useEffect(() => {
    // What is known about a deletion they asked for is already in this page's place,
    // until it turns out to be refused.
    if (leaving && confirmed && !deletion) router.replace("/sign-in");
  }, [leaving, confirmed, deletion, router]);
  useEffect(() => {
    if (pathname !== "/transactions") dropHandOver();
    if (pathname !== "/accounts") {
      dropBank();
      quarter.drop();
    }
    if (pathname !== "/overview/recurring") payment.drop();
    if (pathname !== "/investments") investment.drop();
  }, [pathname]);
  const signedIn = snapshot.sessionId !== null;
  // A later sign-in starts over: the failed sign-out before it is no longer waiting.
  const [hadSession, setHadSession] = useState(signedIn);
  if (hadSession !== signedIn) {
    setHadSession(signedIn);
    if (signedIn) setLeaving(false);
  }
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
  if (signedOut)
    return (
      <SignedOut
        config={config}
        deletion={deletion}
        failure={
          leaving && session && snapshot.error ? (
            <SignOutFailed
              message={snapshot.error.message}
              retry={() => void session.retry()}
            />
          ) : null
        }
        // After a failure, the sign-in step in this page's place offers to try again.
        leaving={
          leaving && (confirmed || snapshot.pendingAction === "signing_out")
        }
      />
    );
  return (
    <AppShell signOut={signOut} hideMenu={!signedIn}>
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
