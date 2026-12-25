"use client";

import { useEffect, useId, useRef, useState, type Ref } from "react";
import { ACCOUNT_TYPE_LABELS } from "../../components/account-balance-card-format";
import { balanceLabel } from "../../components/accounts/balance-label";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../../components/transactions/transactions.styles";
import { formatTransactionDate } from "../../components/transactions/transactions.format";
import { HEADING_CLASS } from "./bank-card";
import type { Bank, Copy } from "./bank-state";
import { bankName } from "./bank-status";

const labels: Partial<Record<Copy["kind"], string>> = ACCOUNT_TYPE_LABELS;

export function copyName({ name, mask }: Pick<Copy, "name" | "mask">) {
  if (name) return name;
  return mask ? `the account ending in ${mask}` : "the new account";
}

function Details({
  title,
  name,
  lines,
}: {
  title: string;
  name: string;
  lines: readonly (string | null)[];
}) {
  return (
    <div className="min-w-0 rounded-2xl border border-ink/10 bg-ivory p-4">
      <p className="text-sm text-ink">{title}</p>
      <p className="mt-1 font-semibold">{name}</p>
      <ul className="mt-1 text-sm leading-6 tabular-nums">
        {lines.map((line) => line && <li key={line}>{line}</li>)}
      </ul>
    </div>
  );
}

/**
 * Asks whether an account that the bank lists as new is one that is already here.
 * The answer can't be undone, so it takes a second step.
 */
export function CopyQuestion({
  bank,
  copy,
  accounts,
  locked,
  problem,
  articleRef,
  onAnswer,
}: {
  bank: Bank;
  copy: Copy;
  /** Undefined until they have loaded, because nobody can compare without them. */
  accounts: readonly ManualAccountRecord[] | undefined;
  /** While this answer or something else is on its way. */
  locked: boolean;
  /** Why the last answer did not work. */
  problem: string | null;
  articleRef?: Ref<HTMLElement>;
  onAnswer: (sameAs: ManualAccountRecord | null) => Promise<unknown>;
}) {
  const id = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const confirmRef = useRef<HTMLDivElement>(null);
  const problemRef = useRef<HTMLParagraphElement>(null);
  /** What the owner is about to confirm. Null stands for another account. */
  const [choice, setChoice] = useState<ManualAccountRecord | null>();
  const [sending, setSending] = useState(false);
  const name = copyName(copy);
  const title = copy.name ?? name[0].toUpperCase() + name.slice(1);
  const candidates = copy.may_be.map((account) =>
    accounts?.find((row) => row.id === account),
  );
  const known = candidates.filter((row) => row !== undefined);
  const confirming = choice !== undefined;
  /** Accounts at one bank can share a name, and then what differs tells them apart. */
  const label = (row: ManualAccountRecord) => {
    const balance = (of: ManualAccountRecord) =>
      balanceLabel(of.accountType, of.currentBalance);
    const twins = known.filter(
      ({ id, name }) => id !== row.id && name === row.name,
    );
    if (!twins.length) return row.name;
    const kind = twins.some((one) => one.accountType !== row.accountType);
    const day = twins.some((one) => balance(one) === balance(row));
    const date = day && row.currentBalance?.asOfDate;
    return `${row.name} (${kind ? `${labels[row.accountType] ?? "Account"}, ` : ""}last balance ${balance(row)}${date ? ` as of ${formatTransactionDate(date)}` : ""})`;
  };
  /** Those that look the same can't be told apart, and the answer is final. */
  const answers = known.filter(
    (row) =>
      !known.some(
        (other) => other.id !== row.id && label(other) === label(row),
      ),
  );
  // With their only account taken, the API adds these as different ones.
  const settledToo = bank.possible_copies.filter(
    ({ id, may_be }) =>
      choice && id !== copy.id && may_be.every((one) => one === choice.id),
  );

  useEffect(() => {
    if (confirming) confirmRef.current?.focus();
  }, [confirming]);
  useEffect(() => {
    if (problem) problemRef.current?.focus();
  }, [problem]);
  async function send(answer: ManualAccountRecord | null) {
    setSending(true);
    await onAnswer(answer);
    // If it worked, the question is gone.
    setSending(false);
    setChoice(undefined);
  }

  return (
    <article
      ref={articleRef}
      aria-labelledby={id}
      className="min-w-0 rounded-3xl border border-warning bg-white p-4 text-ink wrap-anywhere sm:p-6"
    >
      <h3
        id={id}
        ref={headingRef}
        tabIndex={-1}
        className={`${HEADING_CLASS} text-xl`}
      >
        Is {name} an account you already have?
      </h3>
      <p className="mt-3 max-w-prose leading-7">
        {bankName(bank)} lists it as new, but it looks like{" "}
        {copy.may_be.length === 1 ? "one" : "some"} you have here. Banks
        sometimes give an account a new ID. Its money is left out of your totals
        until you answer.
      </p>
      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Details
          title="Listed as new"
          name={title}
          lines={[
            `${labels[copy.kind] ?? "Account"} · ${copy.currency}`,
            copy.mask && `Number ends in ${copy.mask}`,
          ]}
        />
        {known.map((row) => (
          <Details
            key={row.id}
            title={row.archivedAt ? "Already here, archived" : "Already here"}
            name={row.name}
            lines={[
              `${labels[row.accountType] ?? "Account"} · ${row.currency}`,
              `Last balance ${balanceLabel(row.accountType, row.currentBalance)}`,
              row.currentBalance &&
                `As of ${formatTransactionDate(row.currentBalance.asOfDate)}`,
            ]}
          />
        ))}
      </div>

      {problem ? (
        <p
          ref={problemRef}
          role="alert"
          tabIndex={-1}
          className={`${ERROR_BOX_CLASS} mt-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`}
        >
          {problem}
        </p>
      ) : null}

      {known.length < candidates.length ? (
        <p className="mt-4 text-sm leading-6">
          You can answer once your accounts below have loaded.
        </p>
      ) : confirming ? (
        <div
          ref={confirmRef}
          role="group"
          aria-label="Confirm your answer"
          tabIndex={-1}
          className={`${NOTICE_BOX_CLASS} mt-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`}
        >
          <div>
            <p className="font-semibold">
              {choice
                ? `${title} and ${label(choice)} are the same account?`
                : `${title} is a different account?`}
            </p>
            <p className="mt-1">
              {choice
                ? `${choice.name} keeps its name and history, and goes on with the bank’s new updates. If they are two accounts after all, their histories get mixed.`
                : `It is added, and counts in your totals once an update brings its balance. ${known.map(label).join(" and ")} ${known.length === 1 ? "stays and counts" : "stay and count"} as before, although your bank no longer lists ${known.length === 1 ? "it" : "them"}. If it is the same account after all, its money counts twice.`}{" "}
              {settledToo.length
                ? `Then only a different account is left for ${settledToo.map(copyName).join(" and ")}, so aadaa adds that as well. `
                : null}
              <strong>You can’t undo this answer.</strong>
            </p>
            <p role="status" className={sending ? "mt-2" : "sr-only"}>
              {sending ? "Saving your answer…" : ""}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                aria-disabled={locked || undefined}
                onClick={() => {
                  if (!locked) void send(choice);
                }}
                className={PRIMARY_BUTTON_CLASS}
              >
                {choice
                  ? "Confirm: same account"
                  : "Confirm: different account"}
              </button>
              <button
                type="button"
                aria-disabled={locked || undefined}
                onClick={() => {
                  if (locked) return;
                  setChoice(undefined);
                  headingRef.current?.focus();
                }}
                className={SECONDARY_BUTTON_CLASS}
              >
                Go back
              </button>
            </div>
          </div>
        </div>
      ) : (
        <>
          <p className="mt-4 text-sm leading-6">
            Not sure? Compare them in your bank’s own app first. This question
            stays here.
          </p>
          {answers.length < known.length ? (
            <p className="mt-3 text-sm leading-6">
              Some of the accounts you have look alike here, so you can’t choose
              between them. A wrong choice would mix two histories. Leave the
              question open if this may be one of them.
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap gap-2">
            {answers.map((row) => (
              <button
                key={row.id}
                type="button"
                onClick={() => setChoice(row)}
                className={SECONDARY_BUTTON_CLASS}
              >
                Same as {label(row)}
              </button>
            ))}
            <button
              type="button"
              onClick={() => setChoice(null)}
              className={SECONDARY_BUTTON_CLASS}
            >
              A different account
            </button>
          </div>
        </>
      )}
    </article>
  );
}
