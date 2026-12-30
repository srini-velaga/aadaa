"use client";

import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";

import { HEADING_CLASS } from "./bank-card";
import { bankName, type BankView } from "./bank-status";
import { type Bank, isOver } from "./bank-state";
import type { BankSource, Connected, Links } from "./banks";
import { FreeLinks, NONE_LEFT } from "./free-links";
import {
  Agreement,
  ignoreEnded,
  PlaidStatus,
  usePlaidSteps,
} from "./plaid-steps";

type Question = Extract<Connected, { state: "duplicate" | "unsure" }>;

/** The terms, Plaid's sign-in and everything that can come of it. */
export function ConnectBank({
  source,
  banks,
  back,
  onBusy,
  onQuestion,
  onDuplicate,
  onUnsure,
  onConnected,
  onRepair,
  onNoneLeft,
  onClose,
}: {
  source: BankSource;
  banks: readonly BankView[];
  /** Stands above the title. */
  back: ReactNode;
  onBusy: (busy: boolean) => void;
  /** Whether a sign-in waits for an answer, which would be lost with this. */
  onQuestion: (open: boolean) => void;
  /** Reads the banks again, because the page may not know the one that exists. */
  onDuplicate: () => Promise<unknown>;
  onUnsure: () => void;
  onConnected: (bank: Bank) => void;
  onRepair: (id: string) => void;
  /** Every free link is used, so the page has to know that too. */
  onNoneLeft: () => void;
  onClose: () => void;
}) {
  const id = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);

  const answerRef = useRef<HTMLDivElement>(null);
  const { step, setStep, start: openWindow, stop } = usePlaidSteps();
  /** The version of the terms that the owner agreed to. */
  const agreed = useRef("");
  const [version, setVersion] = useState(0);
  const [message, setMessage] = useState<string | null>(null);
  const [question, setQuestion] = useState<Question | null>(null);
  const [links, setLinks] = useState<Links | null>(null);
  const [full, setFull] = useState(false);
  // Nobody agrees without having seen the limit, so both load or neither does.
  const load = useCallback(async () => {
    const [terms, found] = await Promise.all([source.terms(), source.links()]);
    setLinks(found);
    return found && terms;
  }, [source]);
  /** The banks that were there when Plaid was opened. */
  const [known, setKnown] = useState<readonly string[]>([]);

  useEffect(() => headingRef.current?.focus(), []);

  useEffect(() => {
    if (message || question) answerRef.current?.focus();
  }, [message, question]);

  const asking = question !== null;
  useEffect(() => {
    onQuestion(asking);
    return () => onQuestion(false);
  }, [asking, onQuestion]);

  async function run(work: Promise<Connected>) {
    setMessage(null);
    setQuestion(null);
    if (question?.state !== "unsure") setKnown(banks.map((bank) => bank.id));
    onBusy(true);
    const result = await work;
    if (result.state === "duplicate") await onDuplicate();
    if (result.state === "unsure") onUnsure();
    onBusy(false);
    setStep(null);
    if (result.state === "connected") return onConnected(result.bank);
    if (result.state === "stopped") return setMessage(result.message);
    if (result.state === "limit") {
      setFull(true);
      onNoneLeft();
      return setMessage(`${NONE_LEFT} Nothing was connected.`);
    }
    if (result.state !== "terms") return setQuestion(result);
    setMessage("The terms have changed. Read them again before you agree.");
    setVersion((n) => n + 1);
  }

  function start(duplicateOf: string | null) {
    run(source.connect(agreed.current, duplicateOf, openWindow())).catch(
      ignoreEnded,
    );
  }

  function goOn(asked: Question) {
    const { request } = asked;
    // Without a request that sign-in is used up, so it takes another one.
    if (!request)
      return start(asked.state === "duplicate" ? asked.institution : null);
    setStep("finishing");
    run(source.finish(request)).catch(ignoreEnded);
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
    <section aria-labelledby={id} className={`${TILE_CLASS} min-w-0`}>
      {back}
      <h2
        id={id}
        ref={headingRef}
        tabIndex={-1}
        className={`${HEADING_CLASS} text-xl`}
      >
        Connect a bank
      </h2>

      <PlaidStatus
        step={step}
        finishing="Connecting your bank. This can take a minute or two. Stay on this page…"
      />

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
          onClick={stop}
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
            Check later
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
      ) : null}
      <Agreement
        hidden={step !== null || question !== null || full}
        key={version}
        before={links && <FreeLinks links={links} />}
        load={load}
        cancel="Cancel"
        onAgree={(terms) => {
          agreed.current = terms.version;
          start(null);
        }}
        onCancel={onClose}
      />
    </section>
  );
}
