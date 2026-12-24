"use client";

import { useEffect, useId, useRef, useState } from "react";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../../components/transactions/transactions.styles";
import { Loading, Retry } from "../../components/report";
import { HEADING_CLASS } from "./bank-card";
import { bankName, type BankView } from "./bank-status";
import type { Bank, BankSource, Connected, Terms } from "./banks";
import { openPlaid } from "./plaid-link";

type Question = Extract<Connected, { state: "duplicate" | "unsure" }>;

/** Ignores work for a session that is over. Its page is gone by then. */
export function ignoreEnded(error: unknown) {
  if (!(error instanceof DOMException && error.name === "AbortError"))
    throw error;
}

/** The terms, Plaid's sign-in and everything that can come of it. */
export function ConnectBank({
  source,
  banks,
  onBusy,
  onConnected,
  onRepair,
  onClose,
}: {
  source: BankSource;
  banks: readonly BankView[];
  onBusy: (busy: boolean) => void;
  onConnected: (bank: Bank) => void;
  onRepair: (id: string) => void;
  onClose: () => void;
}) {
  const id = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const answerRef = useRef<HTMLDivElement>(null);
  const stopRef = useRef<AbortController | null>(null);
  const [terms, setTerms] = useState<Terms | null>();
  const [attempt, setAttempt] = useState(0);
  const [step, setStep] = useState<"plaid" | "finishing" | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [question, setQuestion] = useState<Question | null>(null);

  useEffect(() => {
    headingRef.current?.focus();
    return () => stopRef.current?.abort();
  }, []);

  useEffect(() => {
    let current = true;
    source.terms().then((found) => {
      if (current) setTerms(found);
    }, ignoreEnded);
    return () => {
      current = false;
    };
  }, [source, attempt]);

  useEffect(() => {
    if (message || question) answerRef.current?.focus();
  }, [message, question]);

  function readTerms() {
    setTerms(undefined);
    setAttempt((n) => n + 1);
  }

  async function run(work: (signal: AbortSignal) => Promise<Connected>) {
    const stop = new AbortController();
    stopRef.current = stop;
    setMessage(null);
    setQuestion(null);
    onBusy(true);
    const result = await work(stop.signal);
    onBusy(false);
    setStep(null);
    if (result.state === "connected") return onConnected(result.bank);
    if (result.state === "stopped") return setMessage(result.message);
    if (result.state !== "terms") return setQuestion(result);
    setMessage("The terms have changed. Read them again before you agree.");
    readTerms();
  }

  function start(linkDuplicate: boolean) {
    if (!terms) return;
    run((signal) => {
      setStep("plaid");
      return source.connect(terms.version, linkDuplicate, async (token) => {
        const result = await openPlaid(token, signal);
        if (result.state === "finished") setStep("finishing");
        return result;
      });
    }).catch(ignoreEnded);
  }

  function goOn({ request }: Question) {
    // Without a request that sign-in is used up, so it takes another one.
    if (!request) return start(true);
    run(() => {
      setStep("finishing");
      return source.finish(request);
    }).catch(ignoreEnded);
  }

  const existing =
    question?.state === "duplicate"
      ? banks.find((bank) => bank.id === question.existing)
      : undefined;
  const name = existing ? bankName(existing) : "This bank";
  const over =
    existing?.state === "disconnected" || existing?.state === "disconnecting";

  return (
    <section
      aria-labelledby={id}
      aria-busy={step !== null || undefined}
      className="mt-5 rounded-3xl border border-ink/10 bg-white p-4 text-ink sm:p-6"
    >
      <h3
        id={id}
        ref={headingRef}
        tabIndex={-1}
        className={`${HEADING_CLASS} text-xl`}
      >
        Connect a bank
      </h3>

      <p
        role="status"
        className={step ? "mt-4 max-w-prose leading-7" : "sr-only"}
      >
        {step === "plaid"
          ? "Continue in Plaid’s window. If your bank opens its own page or app, finish there, then come back to this page."
          : step === "finishing"
            ? "Connecting your bank. This can take a minute or two…"
            : ""}
      </p>

      {message || question ? (
        <div
          ref={answerRef}
          role="alert"
          tabIndex={-1}
          className={`${message ? ERROR_BOX_CLASS : NOTICE_BOX_CLASS} mt-4 max-w-prose wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`}
        >
          {message ??
            (question?.state === "unsure"
              ? "We don’t know yet whether your bank is connected. Checking again is safe and never connects it twice."
              : over
                ? `${name} was connected before, and its old accounts still count in your totals. Connecting it again would count the same money twice. Archive those accounts first, then connect the bank again.`
                : existing?.action
                  ? `${name} seems to be connected already, but it needs your attention. Connecting it again would count the same accounts twice. Repair that connection instead.`
                  : `${name} seems to be connected already. Connecting it again would count the same accounts twice.`)}
        </div>
      ) : null}

      {step === "plaid" ? (
        <button
          type="button"
          onClick={() => stopRef.current?.abort()}
          className={`${SECONDARY_BUTTON_CLASS} mt-4`}
        >
          Stop connecting
        </button>
      ) : step ? null : question?.state === "unsure" ? (
        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => goOn(question)}
            className={PRIMARY_BUTTON_CLASS}
          >
            Check again
          </button>
          <button
            type="button"
            onClick={onClose}
            className={SECONDARY_BUTTON_CLASS}
          >
            Close
          </button>
        </div>
      ) : question ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {existing?.action ? (
            <button
              type="button"
              onClick={() => onRepair(existing.id)}
              className={PRIMARY_BUTTON_CLASS}
            >
              {existing.action === "reconnect"
                ? `Reconnect ${name}`
                : `Try ${name} again`}
            </button>
          ) : null}
          <button
            type="button"
            onClick={onClose}
            className={
              existing?.action ? SECONDARY_BUTTON_CLASS : PRIMARY_BUTTON_CLASS
            }
          >
            Don’t connect it
          </button>
          <button
            type="button"
            onClick={() => goOn(question)}
            className={SECONDARY_BUTTON_CLASS}
          >
            Connect it anyway
          </button>
        </div>
      ) : (
        <>
          <div className="mt-4">
            {terms === undefined ? (
              <Loading name="Terms" />
            ) : terms === null ? (
              <Retry name="The terms" retry={readTerms} />
            ) : (
              <ul className="max-w-prose list-disc space-y-2 pl-5 leading-7">
                {terms.summary.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            )}
          </div>
          <div className="mt-5 flex flex-wrap gap-2">
            {terms ? (
              <button
                type="button"
                onClick={() => start(false)}
                className={PRIMARY_BUTTON_CLASS}
              >
                I agree, continue to Plaid
              </button>
            ) : null}
            <button
              type="button"
              onClick={onClose}
              className={SECONDARY_BUTTON_CLASS}
            >
              Cancel
            </button>
          </div>
        </>
      )}
    </section>
  );
}
