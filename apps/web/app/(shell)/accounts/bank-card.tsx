"use client";

import {
  CircleSlash,
  Check,
  Landmark,
  RefreshCw,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";
import { validateAuthenticatorCode } from "../../components/auth/auth.validation";
import { CodeForm } from "../../components/auth/code-form";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { isOver } from "./bank-state";
import {
  bankName,
  bankStatus,
  canShare,
  investmentsText,
  sharesInvestments,
  type BankStatus,
  type BankView,
} from "./bank-status";
import type { Links } from "./banks";
import { noneLeft } from "./free-links";
import { PLAID_HINT } from "./plaid-steps";

export const HEADING_CLASS =
  "w-fit rounded-lg font-bold tracking-tight wrap-anywhere focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink";

const BADGES = {
  good: { Icon: Check, colors: "bg-mint" },
  working: { Icon: RefreshCw, colors: "border border-muted bg-white" },
  problem: {
    Icon: TriangleAlert,
    colors: "border border-warning bg-caution text-warning",
  },
  over: { Icon: CircleSlash, colors: "bg-soft" },
};

function StatusBadge({ status: { tone, label } }: { status: BankStatus }) {
  const { Icon, colors } = BADGES[tone];
  return (
    <span
      className={`mt-1 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-sm font-medium ${colors}`}
    >
      <Icon size={16} aria-hidden className="shrink-0" />
      {label}
    </span>
  );
}

/** What a disconnect does, and the code that confirms it. */
function DisconnectPanel({
  name,
  investments,
  full,
  busy,
  refusal,
  onSubmit,
  onCancel,
}: {
  name: string;
  /** Whether the owner shares investments too. */
  investments: boolean;
  /** Whether no free bank link is left. */
  full: boolean;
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
        {full
          ? "You have no free bank link left, and disconnecting does not give one back. So you can’t connect this bank again later."
          : "To use this bank again later, you connect it as new. That uses another of your free bank links, because disconnecting does not give one back."}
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
  links,
  accounts,
  renderAccount,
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
  /** Null while they are not known. */
  links: Links | null;
  /** Its accounts that are not archived. */
  accounts: readonly ManualAccountRecord[];
  renderAccount: (account: ManualAccountRecord) => ReactNode;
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
  const status = bankStatus(bank, links);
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
      className={`${TILE_CLASS} flex min-w-0 flex-col wrap-anywhere`}
    >
      <div className="flex flex-wrap items-start gap-x-3.5 gap-y-2">
        <span
          aria-hidden="true"
          className="grid size-13 shrink-0 place-items-center rounded-2xl bg-other-tint text-other-text"
        >
          <Landmark size={24} />
        </span>
        <div className="min-w-0 grow basis-40">
          <h3
            id={id}
            ref={headingRef}
            tabIndex={-1}
            className={`${HEADING_CLASS} text-xl`}
          >
            {name}
          </h3>
          <StatusBadge status={status} />
        </div>
      </div>
      {accounts.length ? (
        <div className="mt-4 divide-y divide-ink/10 border-t border-ink/10">
          {accounts.map(renderAccount)}
        </div>
      ) : bank.accounts.length ? null : (
        <p className="mt-4 text-sm leading-6 text-muted">
          {connected
            ? "None of its accounts can be shown yet."
            : "Its accounts are archived."}
        </p>
      )}
      <p className="mt-4 text-sm leading-6 text-muted">{status.text}</p>
      {investments ? (
        <p className="mt-2 text-sm leading-6 text-muted">{investments}</p>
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
          full={links !== null && noneLeft(links)}
          {...disconnect}
        />
      ) : sharing ? (
        sharing
      ) : repairing === "plaid" ? (
        <button
          type="button"
          onClick={onStopRepair}
          className={`${SECONDARY_BUTTON_CLASS} mt-4 self-start`}
        >
          Stop
        </button>
      ) : connected && !repairing ? (
        <div className="mt-auto flex flex-wrap gap-2 pt-5">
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
