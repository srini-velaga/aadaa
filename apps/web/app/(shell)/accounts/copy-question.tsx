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
import type { AnsweredCopy, Bank, Copy } from "./bank-state";
import { bankName } from "./bank-status";

const labels: Partial<Record<Copy["kind"], string>> = ACCOUNT_TYPE_LABELS;

export function copyName({ name, mask }: Pick<Copy, "name" | "mask">) {
  if (name) return name;
  return mask ? `the account ending in ${mask}` : "the new account";
}

export function copyTitle(copy: Pick<Copy, "name" | "mask">) {
  const name = copyName(copy);
  return copy.name ?? name[0].toUpperCase() + name.slice(1);
}

/** Accounts at one bank can share a name, and then what differs tells them apart. */
export function nameAmong(
  row: ManualAccountRecord,
  others: readonly ManualAccountRecord[],
) {
  const balance = (of: ManualAccountRecord) =>
    balanceLabel(of.accountType, of.currentBalance);
  const twins = others.filter(
    ({ id, name }) => id !== row.id && name === row.name,
  );
  if (!twins.length) return row.name;
  // Some banks give all accounts of a member the same digits.
  if (row.mask && twins.every(({ mask }) => mask !== row.mask))
    return `${row.name} (ends in ${row.mask})`;
  const kind = twins.some((one) => one.accountType !== row.accountType);
  const day = twins.some((one) => balance(one) === balance(row));
  const date = day && row.currentBalance?.asOfDate;
  return `${row.name} (${kind ? `${labels[row.accountType] ?? "Account"}, ` : ""}last balance ${balance(row)}${date ? ` as of ${formatTransactionDate(date)}` : ""})`;
}

/** What the owner said last. The name is that of the account it is the same as. */
export function answerText(answer: AnsweredCopy, name: string | undefined) {
  const title = copyTitle(answer);
  return answer.same_as === null
    ? `You said that ${title} is a different account`
    : `You said that ${title} is the same account as ${name ?? "one you had"}`;
}

/**
 * What another answer does, now that the account has been counted for a while. While an
 * earlier change waits, the page does not know what holds until it is done.
 */
function changeText(
  title: string,
  choice: string | null,
  old: string | undefined,
  waiting: boolean,
) {
  const sent = `everything your bank sent for ${title} under its new ID`;
  if (waiting)
    return choice
      ? `${choice} gets ${sent}, so its money counts once.`
      : `${title} is an account of its own, with ${sent}. Both count in your totals.`;
  if (!choice)
    return `${title} becomes an account of its own and takes ${sent} with it. ${old ?? "The other account"} keeps what it had before. Both count in your totals.`;
  if (old)
    return `${choice} takes over ${sent}. ${old} keeps what it had before.`;
  return `${choice} keeps its name and history and takes over ${sent}. The separate account for ${title} is removed, so its money counts once.`;
}

function Details({
  title,
  name,
  lines,
}: {
  title: string;
  name: string;
  lines: readonly (string | null | undefined)[];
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
 * Asks whether an account that the bank lists as new is one that is already here, or asks
 * again to change the answer. A wrong answer makes totals wrong, so it takes a second step.
 */
export function CopyQuestion({
  bank,
  copy,
  before,
  accounts,
  locked,
  problem,
  articleRef,
  onAnswer,
  onClose,
}: {
  bank: Bank;
  copy: Copy;
  /** The same copy once it is answered, to change that answer. */
  before?: AnsweredCopy;
  /** Undefined until they have loaded, because nobody can compare without them. */
  accounts: readonly ManualAccountRecord[] | undefined;
  /** While this answer or something else is on its way. */
  locked: boolean;
  /** Why the last answer did not work. */
  problem: string | null;
  articleRef?: Ref<HTMLElement>;
  onAnswer: (sameAs: ManualAccountRecord | null) => Promise<unknown>;
  /** Leaves an answer as it is. */
  onClose?: () => void;
}) {
  const id = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const confirmRef = useRef<HTMLDivElement>(null);
  const problemRef = useRef<HTMLParagraphElement>(null);
  /** What the owner is about to confirm. Null stands for another account. */
  const [choice, setChoice] = useState<ManualAccountRecord | null>();
  const [sending, setSending] = useState(false);
  const name = copyName(copy);
  const title = copyTitle(copy);
  const candidates = copy.may_be.map((account) =>
    accounts?.find((row) => row.id === account),
  );
  const known = candidates.filter((row) => row !== undefined);
  const confirming = choice !== undefined;
  const old = known.find((row) => row.id === before?.same_as);
  const label = (row: ManualAccountRecord) => nameAmong(row, known);
  /** Those that look the same can't be told apart, and a wrong guess mixes them up. */
  const choices = known.filter((row) => row !== old || before?.changing);
  const answers = choices.filter(
    (row) =>
      !known.some(
        (other) => other.id !== row.id && label(other) === label(row),
      ),
  );
  // With their only account taken, the API adds these as different ones.
  const settledToo = bank.possible_copies.filter(
    ({ id, may_be }) =>
      choice &&
      id !== copy.id &&
      may_be.length > 0 &&
      may_be.every((one) => one === choice.id),
  );

  const changing = before !== undefined;
  useEffect(() => {
    if (changing) headingRef.current?.focus();
  }, [changing]);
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
        {before
          ? `Change your answer about ${name}`
          : `Is ${name} an account you already have?`}
      </h3>
      <p className="mt-3 max-w-prose leading-7">
        {before ? (
          <>
            {answerText(before, old && label(old))}. If that is wrong, choose
            what it is. aadaa then moves its balances, transactions and holdings
            to the right account.
          </>
        ) : copy.may_be.length ? (
          <>
            {bankName(bank)} lists it as new, but it looks like{" "}
            {copy.may_be.length === 1 ? "one" : "some"} you have here. Banks
            sometimes give an account a new ID. Its money is left out of your
            totals until you answer.
          </>
        ) : (
          <>
            You just said which account the one it looks like is. So this one is
            added as a different account once that is done, and counts in your
            totals from then on.
          </>
        )}
      </p>
      <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Details
          title={before ? "From your bank" : "Listed as new"}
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
              row.mask && `Number ends in ${row.mask}`,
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
      ) : !candidates.length ? null : confirming ? (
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
              {before
                ? changeText(
                    title,
                    choice && label(choice),
                    old && label(old),
                    before.changing,
                  )
                : choice
                  ? `${label(choice)} keeps its name and history, and goes on with the bank’s new updates. If they are two accounts after all, their histories get mixed.`
                  : `It is added, and counts in your totals once an update brings its balance. ${known.map(label).join(" and ")} ${known.length === 1 ? "stays and counts" : "stay and count"} as before, although your bank no longer lists ${known.length === 1 ? "it" : "them"}. If it is the same account after all, its money counts twice.`}{" "}
              {settledToo.length
                ? `Then only a different account is left for ${settledToo.map(copyName).join(" and ")}, so aadaa adds that as well. `
                : null}
              {before
                ? "This usually takes a few minutes. Until then your totals follow the answer before."
                : "If the answer turns out wrong, you can usually change it under the bank below, until you disconnect it."}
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
            Not sure? Compare them in your bank’s own app first.
            {before ? null : " This question stays here."}
          </p>
          {answers.length < choices.length ? (
            <p className="mt-3 text-sm leading-6">
              Some of the accounts you have look alike here, so you can’t choose
              between them. A wrong choice would mix two histories.{" "}
              {before
                ? "Keep your answer if this may be one of them."
                : "Leave the question open if this may be one of them."}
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
            {before && before.same_as === null && !before.changing ? null : (
              <button
                type="button"
                onClick={() => setChoice(null)}
                className={SECONDARY_BUTTON_CLASS}
              >
                A different account
              </button>
            )}
          </div>
        </>
      )}
      {onClose && !confirming ? (
        <button
          type="button"
          onClick={onClose}
          className={`${SECONDARY_BUTTON_CLASS} mt-3`}
        >
          Keep my answer
        </button>
      ) : null}
    </article>
  );
}
