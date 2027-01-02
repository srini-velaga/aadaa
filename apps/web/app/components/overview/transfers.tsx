"use client";

import type { components } from "@finance/api-client";
import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { transferKey } from "../transactions/transfer-choice";
import {
  accountName,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import type {
  AnsweredElsewhere,
  AnswerTransfer,
  AnswerTransferInput,
  TransactionTransfer,
  TransferSaveStatus,
} from "../transactions/transactions.types";
import type { AccountNames } from "./coverage";
import { exactMoney } from "./format";

type Schema = components["schemas"];
type Pair = Schema["Transfer"];

function idsOf({ outflow, inflow }: Pair) {
  return { outflowId: outflow.id, inflowId: inflow.id };
}

type Standing = Pick<TransactionTransfer, "state" | "accepted">;

interface Answered {
  pair: Pair;
  save?: TransferSaveStatus;
  /** The last answer is known not to be saved. It stays so while it is tried again. */
  refused?: boolean;
  /** What the API said, until a newer list than the one on screen then arrives. */
  now?: Standing & { list?: object };
}

/**
 * The answers given on a page. They outlive the list of questions, which is read again
 * after each one. Only signed-in pages can save, so the demo passes no `send`.
 */
export function useTransferAnswers(
  send: AnswerTransfer | undefined,
  /** Told whether the answer is known to be saved. */
  refresh: (saved: boolean) => void,
) {
  const [answered, setAnswered] = useState<Readonly<Record<string, Answered>>>(
    {},
  );
  /** For a list of transactions on the same page. */
  const [changed, setChanged] = useState<AnsweredElsewhere>();
  const shown = useRef<object>(undefined);

  function save(input: AnswerTransferInput) {
    const result = send!(input);
    // Also without an answer from the API, because it may have been saved.
    void result.then(({ ok }) => refresh(ok));
    return result;
  }

  async function answer(pair: Pair, accepted: boolean | null) {
    const input = { ...idsOf(pair), accepted };
    const record = (entry: Omit<Answered, "pair">) =>
      setAnswered((before) => ({
        ...before,
        [transferKey(input)]: { ...before[transferKey(input)], pair, ...entry },
      }));
    record({ save: { status: "saving", ...input } });
    const result = await save(input);
    if (!result.ok) {
      const { error, unconfirmed } = result;
      // The queue may clear on reread even if both PUT responses were lost.
      // Reload the rows too, so the saved answer can be undone in details.
      if (unconfirmed) setChanged({ ...input, transactions: [], unconfirmed });
      record({
        save: { status: "failed", ...input, error, unconfirmed },
        refused: !unconfirmed,
        // It may have been saved, so only what is read next can tell what stands.
        ...(unconfirmed && { now: undefined }),
      });
      return;
    }
    setChanged({ ...input, transactions: result.transactions });
    record({
      save: { status: "saved", ...input },
      refused: false,
      now: { state: result.state, accepted, list: shown.current },
    });
  }

  /** For an answer given elsewhere on the page, which shows how that went. */
  async function answerElsewhere(input: AnswerTransferInput) {
    const result = await save(input);
    const key = transferKey(input);
    if (result.ok) {
      const { accepted } = input;
      const now = { state: result.state, accepted, list: shown.current };
      setAnswered((before) =>
        before[key]
          ? { ...before, [key]: { pair: before[key].pair, now } }
          : before,
      );
    }
    return result;
  }

  /** Told which list of questions is on screen. */
  function onShow(list: object) {
    shown.current = list;
  }

  return send && { answered, changed, answer, answerElsewhere, onShow };
}

export type TransferAnswers = NonNullable<
  ReturnType<typeof useTransferAnswers>
>;

/** Leads from a total to the questions that can still change it. */
export function ReviewLink({ report }: { report: Schema["CashFlow"] }) {
  // An older API sends no count of cards.
  const count =
    report.transfers_to_review.length + (report.cards_to_review ?? 0);
  if (!count) return null;
  return (
    <Link
      href="/transactions#review"
      className="flex min-h-11 items-center justify-between gap-3 rounded-xl bg-caution px-4 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
    >
      Needs review · {count}
      <ChevronRight aria-hidden size={18} />
    </Link>
  );
}

/** Transfers that need no answer, and count as neither income nor spending. */
export function OneSided({
  report,
  accounts,
}: {
  report: Schema["CashFlow"];
  accounts: AccountNames;
}) {
  // A row can wait for an answer and have no counted match all the same.
  const asked = new Set(
    report.transfers_to_review.flatMap(({ outflow, inflow }) => [
      outflow.id,
      inflow.id,
    ]),
  );
  const rows = report.excluded.filter(
    ({ id, reason }) => reason === "one_sided_transfer" && !asked.has(id),
  );
  return <OneSidedRows rows={rows} accounts={accounts} />;
}

export function OneSidedRows({
  rows,
  accounts,
}: {
  rows: Schema["LedgerRow"][];
  accounts: AccountNames;
}) {
  function describe(row: Schema["LedgerRow"]) {
    return [
      date(row.posted_on),
      accountName(row.account_id, accounts),
      row.merchant,
      exactMoney(row.amount, row.currency),
    ]
      .filter(Boolean)
      .join(" · ");
  }
  if (!rows.length) return null;
  return (
    <details className="text-sm leading-6 text-muted">
      <summary className="min-h-11 cursor-pointer rounded-md py-2.5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
        {`${rows.length} one-sided ${rows.length === 1 ? "transfer" : "transfers"} left out`}
      </summary>
      <p>
        No other side was matched, so these count as neither income nor
        spending.
      </p>
      <ul className="mt-2 space-y-1">
        {rows.map((row) => (
          <li key={row.id}>{describe(row)}</li>
        ))}
      </ul>
    </details>
  );
}
