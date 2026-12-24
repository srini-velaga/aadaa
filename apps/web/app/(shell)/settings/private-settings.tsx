"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { SignInConfig } from "../../session/config";
import type { Session } from "../../session/session";
import { SessionStatus } from "../../session/session-status";
import { SignInPrompt } from "../../session/sign-in-prompt";
import { useSession } from "../../session/use-session";
import {
  type DeletionRequest,
  isUnsure,
  lastDeletion,
  useDeletion,
} from "./deletion";
import { privacySource } from "./private";
import { YourData } from "./your-data";

function SignedInSettings({
  session,
  deletion,
}: {
  session: Session;
  deletion: DeletionRequest | null;
}) {
  const router = useRouter();
  const [source] = useState(() => privacySource(session));
  return (
    <YourData
      source={source}
      deletion={deletion}
      onDeleted={() => {
        // From any other page, which would only ask them to sign in. By now, someone
        // else may have done so.
        if (lastDeletion()) router.push("/settings");
      }}
    />
  );
}

const HEADINGS = {
  waiting: "Waiting for an answer",
  started: "Your data is being deleted",
  unsure: "We could not confirm the deletion",
};

/** What is known about the deletion once the account no longer opens. */
function AfterDeletion({ state }: { state: "waiting" | "started" | "unsure" }) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), []);
  return (
    <section className="rounded-3xl border border-ink/12 bg-white p-6 text-ink sm:p-8">
      <h2
        ref={headingRef}
        tabIndex={-1}
        className="w-fit rounded-lg text-2xl font-semibold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
      >
        {HEADINGS[state]}
      </h2>
      <div className="mt-3 max-w-prose space-y-3 leading-7 text-muted">
        {state === "waiting" ? (
          <p>
            You are signed out, and your request to delete everything has no
            answer yet. This page will show it.
          </p>
        ) : state === "started" ? (
          <>
            <p>
              Your account is closed and you are signed out. Your data is
              usually gone within minutes. Ending access at a bank can take up
              to about a week.
            </p>
            <p>
              We can’t show you here when it is finished, because your sign-in
              is deleted too.
            </p>
          </>
        ) : (
          <p>
            You are signed out, and we never got a clear answer to your request.
            Wait a few minutes, then{" "}
            <Link
              href="/sign-in"
              className="inline-flex min-h-11 items-center font-medium text-ink underline decoration-action underline-offset-2 hover:decoration-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            >
              sign in
            </Link>{" "}
            to check. If you still see your accounts, nothing was deleted and
            you can ask again. If you can’t get in, the deletion has started.
          </p>
        )}
      </div>
    </section>
  );
}

export function PrivateSettings({ config }: { config: SignInConfig }) {
  const { snapshot, session } = useSession(config);
  const deletion = useDeletion();
  if (!snapshot.flow) return <SessionStatus error={snapshot.error} />;
  if (session && snapshot.sessionId)
    return (
      <SignedInSettings
        key={snapshot.sessionId}
        session={session}
        deletion={deletion}
      />
    );
  let state = deletion?.state;
  if (state !== "waiting" && state !== "started" && isUnsure(deletion))
    state = "unsure";
  // The key moves the focus to each new heading.
  if (state && state !== "checking" && state !== "refused")
    return <AfterDeletion key={state} state={state} />;
  return <SignInPrompt subject="settings" />;
}
