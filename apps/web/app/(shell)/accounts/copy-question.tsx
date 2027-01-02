"use client";

import { useEffect, useId, useRef, useState, type Ref } from "react";
import { ACCOUNT_TYPE_LABELS } from "../../components/account-format";
import { balanceLabel } from "../../components/accounts/balance-label";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import { formatTransactionDate } from "../../components/transactions/transactions.format";
import { HEADING_CLASS } from "./bank-card";
import {
  settledBy,
  type AnsweredCopy,
  type Bank,
  type Copy,
} from "./bank-state";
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

/** An account that the owner can choose, as the page calls it. */
export interface Named {
  name: string;
  typedIn: boolean;
}

/** Accounts can share a name, and then what differs tells them apart. */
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
  if (twins.every((one) => !one.readOnly !== !row.readOnly))
    return `${row.name} (${row.readOnly ? "from your bank" : "typed in"})`;
  // Some banks give all accounts of a member the same digits.
  if (row.mask && twins.every(({ mask }) => mask !== row.mask))
    return `${row.name} (ends in ${row.mask})`;
  const kind = twins.some((one) => one.accountType !== row.accountType);
  const day = twins.some((one) => balance(one) === balance(row));
  const date = day && row.currentBalance?.asOfDate;
  return `${row.name} (${kind ? `${labels[row.accountType] ?? "Account"}, ` : ""}last balance ${balance(row)}${date ? ` as of ${formatTransactionDate(date)}` : ""})`;
}

/**
 * What the owner said last. The name is that of the account it is the same as. That one
 * shows the bank's current name, so the two can read the same.
 */
export function answerText(answer: AnsweredCopy, name: string | undefined) {
  const title = copyTitle(answer);
  return answer.same_as === null
    ? `You said that ${title} is a different account`
    : `You said that ${title} is the same account as ${name && name !== title ? name : "one you had"}`;
}

const list = (rows: readonly Named[]) =>
  rows.map(({ name }) => name).join(" and ");

/** What it means that the bank's account takes over from a typed-in one. */
function takesOver(title: string, old: string) {
  return `${old} is archived and keeps its history. It counts until the day of your bank’s first balance, and ${title} from then on. Transactions you uploaded stop counting where your bank’s begin, along with categories you chose for them. Net worth shows no change for a period that includes the switch.`;
}

/** What the owner's first answer does. */
export function confirmText(
  title: string,
  choice: Named | null,
  known: readonly Named[],
) {
  if (choice?.typedIn)
    return `${takesOver(title, choice.name)} If they are two accounts after all, one of them is missing from your totals.`;
  if (choice)
    return `${choice.name} keeps its history and any nickname, and goes on with the bank’s new updates. Without a nickname it shows the name your bank uses now. If they are two accounts after all, their histories get mixed.`;
  const gone = known.filter(({ typedIn }) => !typedIn);
  const unlisted = gone.length
    ? `, although your bank no longer lists ${gone.length < known.length ? list(gone) : known.length === 1 ? "it" : "them"}`
    : "";
  return `It is added, and counts in your totals once an update brings its balance. ${list(known)} ${known.length === 1 ? "stays and counts" : "stay and count"} as before${unlisted}. If it is the same account after all, its money counts twice.`;
}

/**
 * What another answer does, now that the account has been counted for a while. While an
 * earlier change waits, the page does not know what holds until it is done.
 */
export function changeText(
  title: string,
  choice: Named | null,
  old: Named | undefined,
  waiting: boolean,
) {
  const now = "This holds at once.";
  const soon = "This usually takes a few minutes. Until then";
  const follow = `${soon} your totals follow the answer before.`;
  const sent = `everything your bank sent for ${title} under its new ID`;
  if (choice?.typedIn) return `${takesOver(title, choice.name)} ${now}`;
  if (waiting)
    return choice
      ? `${choice.name} gets ${sent}, so its money counts once. ${follow}`
      : `${title} is an account of its own, with ${sent}. Both count in your totals. ${follow}`;
  const again = old?.typedIn
    ? `${old.name} counts again as it did before your answer. `
    : "";
  if (!choice)
    return again
      ? `${again}${title} stays an account of its own. ${now}`
      : `${title} becomes an account of its own and takes ${sent} with it. ${old && old.name !== title ? old.name : "The other account"} keeps what it had before. Both count in your totals. ${follow}`;
  if (old && !old.typedIn)
    return `${choice.name} takes over ${sent}. ${old.name} keeps what it had before. ${follow}`;
  return `${again}${choice.name} keeps its history and any nickname and takes over ${sent}. Without a nickname it shows the name your bank uses now. The separate account for ${title} is removed, so its money counts once. ${soon} ${title} counts as a different account.`;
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
    <div className="min-w-0 rounded-2xl bg-page p-4">
      <p className="text-sm text-muted">{title}</p>
      <p className="mt-1 font-bold">{name}</p>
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
  open,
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
  /** The open questions of every bank, because an answer can settle others too. */
  open: readonly Copy[];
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
  const named = (row: ManualAccountRecord) => ({
    name: label(row),
    typedIn: !row.readOnly,
  });
  const typedIn = known.filter((row) => !row.readOnly).length;
  const looksLike = copy.may_be.length === 1 ? "one" : "some";
  /** Those that look the same can't be told apart, and a wrong guess mixes them up. */
  const choices = known.filter((row) => row !== old || before?.changing);
  const answers = choices.filter(
    (row) =>
      !known.some(
        (other) => other.id !== row.id && label(other) === label(row),
      ),
  );
  // With their only account taken, the API adds these as different ones.
  const settledToo = settledBy(open, copy, choice?.id);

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
      className={`${TILE_CLASS} min-w-0 border border-warning wrap-anywhere`}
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
            what it is. Your accounts and totals then follow your new answer.
          </>
        ) : copy.may_be.length ? (
          <>
            {bankName(bank)} lists it as new, but it looks like {looksLike} you{" "}
            {typedIn && typedIn === known.length
              ? "typed in."
              : `have here. Banks sometimes give an account a new ID${typedIn ? ", or you may have typed it in" : ""}.`}{" "}
            Its money is left out of your totals until you answer.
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
            title={`Already here${row.readOnly ? "" : ", typed in"}${row.archivedAt ? ", archived" : ""}`}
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
          You can answer once your accounts have loaded.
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
            <p className="font-bold">
              {choice
                ? `${title} and ${label(choice)} are the same account?`
                : `${title} is a different account?`}
            </p>
            <p className="mt-1">
              {before
                ? changeText(
                    title,
                    choice && named(choice),
                    old && named(old),
                    before.changing,
                  )
                : confirmText(
                    title,
                    choice && named(choice),
                    known.map(named),
                  )}{" "}
              {settledToo.length
                ? `Then only a different account is left for ${settledToo.map(copyName).join(" and ")}, so aadaa adds that as well. `
                : null}
              {before
                ? null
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
