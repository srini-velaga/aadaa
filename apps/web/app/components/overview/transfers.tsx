"use client";

import type { components } from "@finance/api-client";
import { useEffect, useRef, useState } from "react";
import { TransferChoice, transferKey } from "../transactions/transfer-choice";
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
import { range } from "./period";

type Schema = components["schemas"];
type Pair = Schema["Transfer"];

function idsOf({ outflow, inflow }: Pair) {
  return { outflowId: outflow.id, inflowId: inflow.id };
}

/** The order of the API's list, so that an answered pair stays where it was. */
function position({ outflow, inflow }: Pair) {
  return [outflow.posted_on, outflow.id, inflow.posted_on, inflow.id].join(" ");
}

function monthsOf({ months }: Schema["CashFlow"]) {
  return Object.values(range(months)).join();
}

type Standing = Pick<TransactionTransfer, "state" | "accepted">;

interface Answered {
  pair: Pair;
  save?: TransferSaveStatus;
  /** The months on screen when it was answered last. */
  during?: string;
  /** What the API said, until a newer report than the one on screen then arrives. */
  now?: Standing & { report?: Schema["CashFlow"] };
}

/**
 * The answers given on a page. They outlive the figures, which are read again after each
 * one. Only signed-in pages can save, so the demo passes no `send`.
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
  const shown = useRef<Schema["CashFlow"]>(undefined);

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
    record({
      save: { status: "saving", ...input },
      during: shown.current && monthsOf(shown.current),
    });
    const result = await save(input);
    if (!result.ok) {
      const { error, unconfirmed } = result;
      record({ save: { status: "failed", ...input, error, unconfirmed } });
      return;
    }
    setChanged({ ...input, transactions: result.transactions });
    record({
      save: { status: "saved", ...input },
      now: { state: result.state, accepted, report: shown.current },
    });
  }

  /** For an answer given elsewhere on the page, which shows how that went. */
  async function answerElsewhere(input: AnswerTransferInput) {
    const result = await save(input);
    const key = transferKey(input);
    if (result.ok) {
      const { accepted } = input;
      const now = { state: result.state, accepted, report: shown.current };
      setAnswered((before) =>
        before[key]
          ? { ...before, [key]: { pair: before[key].pair, now } }
          : before,
      );
    }
    return result;
  }

  function onShow(report: Schema["CashFlow"]) {
    shown.current = report;
  }

  return send && { answered, changed, answer, answerElsewhere, onShow };
}

export type TransferAnswers = NonNullable<
  ReturnType<typeof useTransferAnswers>
>;

function standing(
  key: string,
  report: Schema["CashFlow"],
  now: Answered["now"],
): Standing {
  if (now?.report === report) return now;
  for (const [state, pairs] of [
    ["review", report.transfers_to_review],
    ["matched", report.matched_transfers],
    ["separate", report.separate_transfers],
  ] as const) {
    const pair = pairs.find((pair) => transferKey(idsOf(pair)) === key);
    if (pair) return { state, accepted: pair.accepted };
  }
  return { state: "separate", accepted: null };
}

export function Transfers({
  report,
  accounts,
  answers,
}: {
  report: Schema["CashFlow"];
  accounts: AccountNames;
  answers?: TransferAnswers;
}) {
  const onShow = answers?.onShow;
  useEffect(() => onShow?.(report));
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
  const pairs = new Map(
    report.transfers_to_review.map((pair) => [transferKey(idsOf(pair)), pair]),
  );
  // An answered pair stays until the page is left, so that its answer can be taken back.
  // A period that it is not in leaves it out, but not before its answer is saved, and
  // not from below the button that saved it.
  const { dateFrom, dateTo } = range(report.months);
  const outside = new Set<string>();
  for (const [key, { pair, save, during }] of Object.entries(
    answers?.answered ?? {},
  )) {
    if (pairs.has(key)) continue;
    const within = [pair.outflow, pair.inflow].some(
      ({ posted_on }) => dateFrom <= posted_on && posted_on <= dateTo,
    );
    const settled = !save || save.status === "saved";
    if (!within && settled && during !== monthsOf(report)) continue;
    if (!within) outside.add(key);
    pairs.set(key, pair);
  }
  function standingOf(key: string, pair: Pair): Standing {
    const now = answers?.answered[key]?.now;
    // This report does not know the pair, so what was known before still holds.
    if (outside.has(key))
      return now ?? { state: "review", accepted: pair.accepted };
    return standing(key, report, now);
  }
  const shown = [...pairs].sort(([, a], [, b]) =>
    position(a) < position(b) ? -1 : 1,
  );
  // A row can wait for an answer above and have no counted match all the same.
  const asked = new Set(
    shown.flatMap(([, { outflow, inflow }]) => [outflow.id, inflow.id]),
  );
  const oneSided = report.excluded.filter(
    ({ id, reason }) => reason === "one_sided_transfer" && !asked.has(id),
  );
  return (
    <>
      {shown.length > 0 && (
        <div className="space-y-2 rounded-xl bg-caution p-4 text-sm">
          <h3 className="font-semibold">Transfers to review</h3>
          {answers && (
            <p className="leading-6">
              You can change an answer later in the transaction’s details.
            </p>
          )}
          {shown.map(([key, pair]) => {
            const from = `From ${describe(pair.outflow)}`;
            const to = `To ${describe(pair.inflow)}`;
            const text = (
              <p>
                {from}
                <br />
                {to}
              </p>
            );
            return answers ? (
              <div key={key} className="border-t border-ink/10 pt-3">
                <TransferChoice
                  {...standingOf(key, pair)}
                  label={`${from}. ${to}`}
                  save={answers.answered[key]?.save}
                  onAnswer={(accepted) => void answers.answer(pair, accepted)}
                >
                  {text}
                </TransferChoice>
              </div>
            ) : (
              <div key={key}>{text}</div>
            );
          })}
        </div>
      )}
      {oneSided.length > 0 && (
        <details className="text-sm leading-6 text-muted">
          <summary className="min-h-11 cursor-pointer rounded-md py-2.5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
            {`${oneSided.length} one-sided ${oneSided.length === 1 ? "transfer" : "transfers"} left out`}
          </summary>
          <p>
            No other side was matched, so these count as neither income nor
            spending.
          </p>
          <ul className="mt-2 space-y-1">
            {oneSided.map((row) => (
              <li key={row.id}>{describe(row)}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}
