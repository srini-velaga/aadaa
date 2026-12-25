import Link from "next/link";
import { useEffect, useRef } from "react";
import { TILE_CLASS } from "../../components/transactions/transactions.styles";
import type { ShownDeletion } from "./deletion";

const HEADINGS = {
  waiting: "Waiting for an answer",
  started: "Your data is being deleted",
  unsure: "We could not confirm the deletion",
};

/** What is known about the deletion once the account no longer opens. */
export function AfterDeletion({ state }: { state: ShownDeletion }) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), []);
  return (
    <section className={`${TILE_CLASS} text-ink`}>
      <h2
        ref={headingRef}
        tabIndex={-1}
        className="w-fit rounded-lg text-2xl font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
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
