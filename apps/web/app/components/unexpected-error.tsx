"use client";

import { TriangleAlert } from "lucide-react";
import { useEffect } from "react";
import { reportError } from "../session/use-session";
import {
  ICON_CLASS,
  PRIMARY_BUTTON_CLASS,
  TILE_CLASS,
} from "./transactions/transactions.styles";

/** Takes the place of a page that ran into a mistake in our code. */
export function UnexpectedError({ error }: { error: Error }) {
  useEffect(() => reportError(error), [error]);
  return (
    <section role="alert" className={`${TILE_CLASS} mt-6`}>
      <span aria-hidden="true" className={ICON_CLASS}>
        <TriangleAlert size={20} />
      </span>
      <h1 className="mt-4 text-2xl font-bold tracking-tight">
        Something went wrong
      </h1>
      <p className="mt-3 max-w-prose leading-7 text-muted">
        This page stopped because of a mistake on our side. What you saved
        before is still there.
      </p>
      {/* A full load, because the page can be older than the published one. */}
      <button
        type="button"
        onClick={() => window.location.reload()}
        className={`${PRIMARY_BUTTON_CLASS} mt-5`}
      >
        Try again
      </button>
    </section>
  );
}
