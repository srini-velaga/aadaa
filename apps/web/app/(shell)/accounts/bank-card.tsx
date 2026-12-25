"use client";

import { useEffect, useId, useRef, type ReactNode } from "react";
import { validateAuthenticatorCode } from "../../components/auth/auth.validation";
import { CodeForm } from "../../components/auth/code-form";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../../components/transactions/transactions.styles";
import { isOver } from "./bank-state";
import {
  bankName,
  bankStatus,
  canShare,
  investmentsText,
  sharesInvestments,
  type BankView,
} from "./bank-status";
import { PLAID_HINT } from "./plaid-steps";

export const HEADING_CLASS =
  "w-fit rounded-lg font-semibold tracking-tight wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink";

const BADGES = {
  good: "bg-mint text-ink",
  working: "border border-ink/15 bg-ivory text-ink",
  problem: "border border-warning bg-caution text-warning",
  over: "bg-soft text-ink",
};

/** What a disconnect does, and the code that confirms it. */
function DisconnectPanel({
  name,
  investments,
  busy,
  refusal,
  onSubmit,
  onCancel,
}: {
  name: string;
  /** Whether the owner shares investments too. */
  investments: boolean;
  busy: boolean;
  refusal: string | null;
  onSubmit: (code: string) => void;
  onCancel: () => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => headingRef.current?.focus(), []);
  return (
    <div className="mt-5 border-t border-ink/10 pt-5 text-sm leading-6">
      <h4 ref={headingRef} tabIndex={-1} className={HEADING_CLASS}>
        Disconnect {name}?
      </h4>
      <p className="mt-3 font-medium">What stops</p>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-muted">
        <li>
          aadaa stops reading new balances
          {investments
            ? ", transactions and investments"
            : " and transactions"}{" "}
          at once.
        </li>
        <li>
          aadaa asks Plaid to end its access to this bank. That can take up to
          about a week if the bank does not answer.
        </li>
      </ul>
      <p className="mt-3 font-medium">What stays</p>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-muted">
        <li>
          The accounts, with all balances
          {investments
            ? ", transactions and investments"
            : " and transactions"}{" "}
          read so far.
        </li>
        <li>
          Each last balance still counts in your totals and gets older. Archive
          an account to leave it out.
        </li>
      </ul>
      <p className="mt-3 text-muted">
        To use this bank again later, you connect it as new.
      </p>
      <p role="status" className={busy ? "mt-4" : "sr-only"}>
        {busy ? "Checking the code and disconnecting…" : ""}
      </p>
      <CodeForm
        legend={`Confirm that you want to disconnect ${name}`}
        label="New code from your authenticator app"
        submit="Disconnect"
        validate={validateAuthenticatorCode}
        disabled={busy}
        refusal={refusal}
        onSubmit={onSubmit}
      />
      <button
        type="button"
        aria-disabled={busy || undefined}
        onClick={() => !busy && onCancel()}
        className={`${SECONDARY_BUTTON_CLASS} mt-3 w-full`}
      >
        Keep it connected
      </button>
    </div>
  );
}

export function BankCard({
  bank,
  accountNames,
  holdsInvestments,
  headingRef,
  locked,
  repairing,
  message,
  answers,
  disconnect,
  sharing,
  onRepair,
  onStopRepair,
  onShare,
  onChangeAnswer,
  onDisconnect,
}: {
  bank: BankView;
  /** Its accounts that are not archived. */
  accountNames: readonly string[];
  /** Whether one of them is an investment account. */
  holdsInvestments: boolean;
  headingRef: (heading: HTMLHeadingElement | null) => void;
  /** While something else is going on. */
  locked: boolean;
  /** Set while it is being repaired. Only Plaid's window can be stopped. */
  repairing: "asking" | "plaid" | null;
  /** Why the last repair stopped. */
  message: string | null;
  /** What the person said about accounts that this bank gave a new ID. */
  answers: readonly { id: string; name: string; text: string }[];
  /** Set while the person is asked to confirm a disconnect. */
  disconnect: {
    busy: boolean;
    refusal: string | null;
    onSubmit: (code: string) => void;
    onCancel: () => void;
  } | null;
  /** Set while the person is asked to share its investments. */
  sharing: ReactNode;
  onRepair: () => void;
  onStopRepair: () => void;
  onShare: () => void;
  onChangeAnswer: (id: string) => void;
  onDisconnect: () => void;
}) {
  const id = useId();
  const name = bankName(bank);
  const status = bankStatus(bank);
  const messageRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (message) messageRef.current?.focus();
  }, [message]);
  const statusRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    // The button that was pressed is gone, and Plaid gives the focus back to this.
    if (repairing) statusRef.current?.focus();
  }, [repairing]);
  const connected = !isOver(bank);
  const investments = investmentsText(bank, holdsInvestments);
  return (
    <article
      aria-labelledby={id}
      className="min-w-0 rounded-3xl border border-ink/10 bg-white p-4 text-ink wrap-anywhere sm:p-6"
    >
      <span
        className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${BADGES[status.tone]}`}
      >
        {status.label}
      </span>
      <h3
        id={id}
        ref={headingRef}
        tabIndex={-1}
        className={`${HEADING_CLASS} mt-2.5 text-xl`}
      >
        {name}
      </h3>
      {accountNames.length || !bank.accounts.length ? (
        <p className="mt-1 text-sm leading-6 text-muted">
          {accountNames.join(", ") ||
            (connected
              ? "None of its accounts can be shown yet."
              : "Its accounts are archived.")}
        </p>
      ) : null}
      <p className="mt-3 text-sm leading-6">{status.text}</p>
      {investments ? (
        <p className="mt-2 text-sm leading-6">{investments}</p>
      ) : null}
      {answers.length ? (
        <ul className="mt-3 border-t border-ink/10 pt-3 text-sm leading-6">
          {answers.map((answer) => (
            <li key={answer.id} className="flex flex-wrap items-center gap-x-2">
              {answer.text}
              <button
                type="button"
                aria-disabled={locked || undefined}
                aria-label={`Change answer about ${answer.name}`}
                onClick={() => !locked && onChangeAnswer(answer.id)}
                className="inline-flex min-h-11 items-center font-medium text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
              >
                Change answer
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {message ? (
        <p
          ref={messageRef}
          role="alert"
          tabIndex={-1}
          className={`${ERROR_BOX_CLASS} mt-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`}
        >
          {message}
        </p>
      ) : null}
      <p
        ref={statusRef}
        role="status"
        tabIndex={-1}
        className={
          repairing
            ? `${NOTICE_BOX_CLASS} mt-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`
            : "sr-only"
        }
      >
        {repairing === "plaid"
          ? PLAID_HINT
          : repairing
            ? "Asking your bank for an update…"
            : ""}
      </p>
      {disconnect ? (
        <DisconnectPanel
          name={name}
          investments={sharesInvestments(bank)}
          {...disconnect}
        />
      ) : sharing ? (
        sharing
      ) : repairing === "plaid" ? (
        <button
          type="button"
          onClick={onStopRepair}
          className={`${SECONDARY_BUTTON_CLASS} mt-4`}
        >
          Stop
        </button>
      ) : connected && !repairing ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {bank.action ? (
            <button
              type="button"
              aria-disabled={locked || undefined}
              aria-label={
                bank.action === "reconnect"
                  ? `Reconnect ${name}`
                  : `Try again: ${name}`
              }
              onClick={() => !locked && onRepair()}
              className={PRIMARY_BUTTON_CLASS}
            >
              {bank.action === "reconnect" ? "Reconnect" : "Try again"}
            </button>
          ) : canShare(bank, holdsInvestments) ? (
            <button
              type="button"
              aria-disabled={locked || undefined}
              aria-label={`Share investments from ${name}`}
              onClick={() => !locked && onShare()}
              className={SECONDARY_BUTTON_CLASS}
            >
              Share investments
            </button>
          ) : null}
          <button
            type="button"
            aria-disabled={locked || undefined}
            aria-label={`Disconnect ${name}`}
            onClick={() => !locked && onDisconnect()}
            className={SECONDARY_BUTTON_CLASS}
          >
            Disconnect
          </button>
        </div>
      ) : null}
    </article>
  );
}
