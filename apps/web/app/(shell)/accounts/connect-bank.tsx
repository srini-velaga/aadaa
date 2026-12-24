"use client";

import { useEffect, useId, useRef, useState } from "react";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../../components/transactions/transactions.styles";
import { Loading, Retry } from "../../components/report";
import { HEADING_CLASS, PLAID_HINT } from "./bank-card";
import { bankName, type BankView } from "./bank-status";
import {
  isOver,
  type Bank,
  type BankSource,
  type Connected,
  type Terms,
} from "./banks";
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
  onDuplicate,
  onUnsure,
  onConnected,
  onRepair,
  onClose,
}: {
  source: BankSource;
  banks: readonly BankView[];
  onBusy: (busy: boolean) => void;
  /** Reads the banks again, because the page may not know the one that exists. */
  onDuplicate: () => Promise<unknown>;
  onUnsure: () => void;
  onConnected: (bank: Bank) => void;
  onRepair: (id: string) => void;
  onClose: () => void;
}) {
  const id = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const answerRef = useRef<HTMLDivElement>(null);
  const stopRef = useRef<AbortController | null>(null);
  const [terms, setTerms] = useState<Terms | null>();
  const [attempt, setAttempt] = useState(0);
  const [step, setStep] = useState<"starting" | "plaid" | "finishing" | null>(
    null,
  );
  const [message, setMessage] = useState<string | null>(null);
  const [question, setQuestion] = useState<Question | null>(null);
  /** The banks that were there when Plaid was opened. */
  const [known, setKnown] = useState<readonly string[]>([]);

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

  useEffect(() => {
    // The button that was pressed is gone, and Plaid gives the focus back to this.
    if (step) statusRef.current?.focus();
  }, [step]);

  function readTerms() {
    setTerms(undefined);
    setAttempt((n) => n + 1);
  }

  async function run(work: (signal: AbortSignal) => Promise<Connected>) {
    const stop = new AbortController();
    stopRef.current = stop;
    setMessage(null);
    setQuestion(null);
    if (question?.state !== "unsure") setKnown(banks.map((bank) => bank.id));
    onBusy(true);
    const result = await work(stop.signal);
    if (result.state === "duplicate") await onDuplicate();
    if (result.state === "unsure") onUnsure();
    onBusy(false);
    setStep(null);
    if (result.state === "connected") return onConnected(result.bank);
    if (result.state === "stopped") return setMessage(result.message);
    if (result.state !== "terms") return setQuestion(result);
    setMessage("The terms have changed. Read them again before you agree.");
    readTerms();
  }

  function start(duplicateOf: string | null) {
    if (!terms) return;
    run((signal) => {
      setStep("starting");
      return source.connect(terms.version, duplicateOf, async (token) => {
        setStep("plaid");
        const result = await openPlaid(token, signal);
        if (result.state === "finished") setStep("finishing");
        return result;
      });
    }).catch(ignoreEnded);
  }

  function goOn(asked: Question) {
    const { request } = asked;
    // Without a request that sign-in is used up, so it takes another one.
    if (!request)
      return start(asked.state === "duplicate" ? asked.institution : null);
    run(() => {
      setStep("finishing");
      return source.finish(request);
    }).catch(ignoreEnded);
  }

  const duplicate = question?.state === "duplicate" ? question : null;
  const existing = banks.find((bank) => bank.id === duplicate?.existing);
  const name = existing && bankName(existing);
  let warning =
    "We don’t know yet whether your bank is connected. Checking again is safe and never connects it twice.";
  const arrived =
    question?.state === "unsure" &&
    banks.find((bank) => !known.includes(bank.id));
  if (arrived)
    warning = `${bankName(arrived)} is connected now. You can close this.`;
  if (duplicate) {
    if (!existing) warning = duplicate.detail;
    else if (isOver(existing))
      warning = `${name} was connected before, and its old accounts still count in your totals. Connecting it again would count the same money twice. Archive those accounts first, then connect the bank again.`;
    else
      warning = `${name} seems to be connected already. Connecting it again would count the same accounts twice.${existing.action ? " It needs your attention, so repair that connection instead." : ""}`;
    if (!duplicate.request)
      warning += " To connect it anyway, you sign in once more.";
  }

  return (
    <section
      aria-labelledby={id}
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
        ref={statusRef}
        role="status"
        tabIndex={-1}
        className={
          step
            ? "mt-4 max-w-prose rounded-lg leading-7 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            : "sr-only"
        }
      >
        {step === "starting"
          ? "Opening Plaid…"
          : step === "plaid"
            ? PLAID_HINT
            : step === "finishing"
              ? "Connecting your bank. This can take a minute or two. Stay on this page…"
              : ""}
      </p>

      {message || question ? (
        <div
          ref={answerRef}
          role="alert"
          tabIndex={-1}
          className={`${message ? ERROR_BOX_CLASS : NOTICE_BOX_CLASS} mt-4 max-w-prose wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`}
        >
          {message ?? warning}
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
                onClick={() => start(null)}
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
