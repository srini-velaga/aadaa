"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Loading, Retry } from "../../components/report";
import {
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../../components/transactions/transactions.styles";
import type { Terms } from "./banks";
import { openPlaid, type PlaidResult } from "./plaid-link";

export const PLAID_HINT =
  "Continue in Plaid’s window. If your bank opens its own page or app, finish there, then come back to this page.";

type Step = "starting" | "plaid" | "finishing" | null;

/** Ignores work for a session that is over. Its page is gone by then. */
export function ignoreEnded(error: unknown) {
  if (!(error instanceof DOMException && error.name === "AbortError"))
    throw error;
}

/** Where a sign-in is. Leaving the page closes Plaid's window too. */
export function usePlaidSteps() {
  const [step, setStep] = useState<Step>(null);
  const stopRef = useRef<AbortController | null>(null);
  useEffect(() => () => stopRef.current?.abort(), []);
  return {
    step,
    setStep,
    stop: () => stopRef.current?.abort(),
    /** Returns what opens the window once there is a token for it. */
    start() {
      const stop = new AbortController();
      stopRef.current = stop;
      setStep("starting");
      return async (token: string): Promise<PlaidResult> => {
        setStep("plaid");
        const result = await openPlaid(token, stop.signal);
        if (result.state === "finished") setStep("finishing");
        return result;
      };
    },
  };
}

export function PlaidStatus({
  step,
  finishing,
}: {
  step: Step;
  finishing: string;
}) {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    // The button that was pressed is gone, and Plaid gives the focus back to this.
    if (step) ref.current?.focus();
  }, [step]);
  const words = { starting: "Opening Plaid…", plaid: PLAID_HINT, finishing };
  return (
    <p
      ref={ref}
      role="status"
      tabIndex={-1}
      className={
        step
          ? "mt-4 max-w-prose rounded-lg leading-7 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          : "sr-only"
      }
    >
      {step ? words[step] : ""}
    </p>
  );
}

/** The terms, and the choice to agree. A new key reads them again, hiding does not. */
export function Agreement({
  hidden,
  before,
  load,
  cancel,
  onAgree,
  onCancel,
}: {
  hidden: boolean;
  /** Stands above the terms once they are there. */
  before?: ReactNode;
  load: () => Promise<Terms | null>;
  cancel: string;
  onAgree: (terms: Terms) => void;
  onCancel: () => void;
}) {
  const [terms, setTerms] = useState<Terms | null>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let current = true;
    load().then((found) => {
      if (current) setTerms(found);
    }, ignoreEnded);
    return () => {
      current = false;
    };
  }, [load, attempt]);
  if (hidden) return null;
  return (
    <>
      <div className="mt-4">
        {terms === undefined ? (
          <Loading name="Terms" />
        ) : terms === null ? (
          <Retry
            name="The terms"
            retry={() => {
              setTerms(undefined);
              setAttempt((n) => n + 1);
            }}
          />
        ) : (
          <>
            {before}
            <ul className="mt-4 max-w-prose list-disc space-y-2 pl-5 leading-7">
              {terms.summary.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </>
        )}
      </div>
      <div className="mt-5 flex flex-wrap gap-2">
        {terms ? (
          <button
            type="button"
            onClick={() => onAgree(terms)}
            className={PRIMARY_BUTTON_CLASS}
          >
            I agree, continue to Plaid
          </button>
        ) : null}
        <button
          type="button"
          onClick={onCancel}
          className={SECONDARY_BUTTON_CLASS}
        >
          {cancel}
        </button>
      </div>
    </>
  );
}
