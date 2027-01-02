"use client";

import { ChevronRight } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { components } from "@finance/api-client";
import { exactMoney } from "./format";
import type { TransferAnswers } from "./transfers";
import { TransferChoice, transferKey } from "../transactions/transfer-choice";
import {
  accountName,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import { TILE_CLASS } from "../transactions/transactions.styles";
import type {
  AnswerCardInput,
  AnswerCardResult,
  CardSaveStatus,
  TransactionAccountOption,
} from "../transactions/transactions.types";
import { UnlinkedCardChoice } from "../transactions/unlinked-card-choice";

type Schema = components["schemas"];
type Pair = Schema["Transfer"];
export type Questions = Pick<Schema["Review"], "transfers" | "cards"> &
  Partial<Pick<Schema["Review"], "answered">>;

const keyOf = ({ outflow, inflow }: Pair) =>
  transferKey({ outflowId: outflow.id, inflowId: inflow.id });
const newest = ({ outflow, inflow }: Pair) =>
  [outflow.posted_on, outflow.id, inflow.id].join(" ");

/** Known not to be saved. An unconfirmed answer can have been, so it follows the list. */
const refused = ({ save }: TransferAnswers["answered"][string]) =>
  save?.status === "failed" && !save.unconfirmed;

const summary =
  "-mx-2 flex min-h-11 cursor-pointer list-none items-center justify-between gap-3 rounded-lg px-2 focus-visible:outline-2 [&::-webkit-details-marker]:hidden";

/**
 * Every question about transfers and cards, in one place. Without `answers` and
 * `onAnswerCard`, as in the demo, they are shown and nothing can be saved.
 */
export function NeedsReview({
  review,
  showEmpty = false,
  queue = false,
  accounts,
  answers,
  onAnswerCard,
}: {
  review: Questions;
  showEmpty?: boolean;
  queue?: boolean;
  accounts: readonly TransactionAccountOption[] | null;
  answers?: TransferAnswers;
  onAnswerCard?: (input: AnswerCardInput) => Promise<AnswerCardResult>;
}) {
  const [saves, setSaves] = useState<Record<string, CardSaveStatus>>({});
  const section = useRef<HTMLElement>(null);
  const heading = useRef<HTMLElement>(null);
  // The Transactions queue follows the refreshed list, and keeps a refused answer's error.
  const pairs = new Map(review.transfers.map((pair) => [keyOf(pair), pair]));
  for (const [key, entry] of Object.entries(answers?.answered ?? {}))
    if (!queue || refused(entry)) pairs.set(key, entry.pair);
  const shown = [...pairs]
    .sort(([, a], [, b]) => (newest(a) < newest(b) ? 1 : -1))
    .flatMap(([key, pair]) => {
      const stands = standing(key);
      return stands ? [{ key, pair, stands }] : [];
    });
  const onShow = answers?.onShow;
  useEffect(() => onShow?.(review));
  // What the API said to the last answer, until a newer list arrives. Nothing for a
  // pair that was taken back and is gone from the list, which may be a confident match.
  function standing(key: string) {
    const { now, save } = answers?.answered[key] ?? {};
    if (now && now.list === review) return now;
    const waits = review.transfers.find((pair) => keyOf(pair) === key);
    if (waits) return { state: "review", accepted: waits.accepted } as const;
    const kept = review.answered?.find((pair) => keyOf(pair) === key);
    // The list has no automatic matches, which taking an answer back can give again.
    if (!kept && now?.state === "matched" && now.accepted === null) return now;
    if (!kept && (now ? now.accepted : save?.accepted) === null) return null;
    // The API says what an answer does: one side may have changed since it was given.
    return kept
      ? { state: kept.state, accepted: kept.accepted }
      : ({ state: "separate", accepted: null } as const);
  }
  const waiting =
    (queue
      ? review.transfers.length
      : shown.filter(({ stands }) => stands.state === "review").length) +
    review.cards.length;
  const counted = Object.values(saves).some((s) => s.status === "saved");
  const empty = !shown.length && !review.cards.length && (queue || !counted);

  // The control in use can leave with its question, so the focus moves to the heading.
  const listed = [
    ...shown.map(({ key }) => key),
    ...review.cards.map(({ id }) => id),
  ].join(" ");
  const before = useRef(listed);
  const emptyText = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    const now = new Set(listed.split(" "));
    const left = before.current.split(" ").some((id) => !now.has(id));
    before.current = listed;
    if (left && document.activeElement === document.body)
      (emptyText.current ?? heading.current)?.focus({ preventScroll: true });
  }, [listed]);

  // A link from a total leads here, where nothing was yet when the page opened.
  useEffect(() => {
    if (!empty && location.hash === "#review")
      section.current?.scrollIntoView();
  }, [empty]);

  if (empty)
    return showEmpty ? (
      <p ref={emptyText} tabIndex={-1} role="status" className={TILE_CLASS}>
        {queue
          ? "All caught up. Select All to see your transactions."
          : "Nothing needs review."}
      </p>
    ) : null;

  async function answerCard(
    transactionId: string,
    counted: boolean,
    payments: number,
  ) {
    const record = (save: CardSaveStatus) =>
      setSaves((before) => ({ ...before, [transactionId]: save }));
    record({ status: "saving" });
    let result: AnswerCardResult;
    try {
      result = await onAnswerCard!({ transactionId, counted, payments });
    } catch {
      result = {
        ok: false,
        error:
          "We could not confirm that your answer was saved. Try it again to be sure.",
      };
    }
    record(
      result.ok
        ? { status: "saved" }
        : { status: "failed", error: result.error },
    );
  }

  return (
    <section
      ref={section}
      id="review"
      aria-labelledby="review-title"
      className={`${TILE_CLASS} scroll-mt-4 p-4 sm:p-6`}
    >
      <details open className="group/review">
        <summary ref={heading} className={summary}>
          <h2
            aria-live="polite"
            id="review-title"
            className="text-lg font-bold"
          >
            Needs review · {waiting}
          </h2>
          <ChevronRight
            aria-hidden
            size={20}
            className="shrink-0 group-open/review:rotate-90"
          />
        </summary>
        <ul className="divide-y divide-ink/8">
          {shown.map(({ key, pair, stands }) => {
            const { outflow, inflow } = pair;
            const from = accountName(outflow.account_id, accounts);
            const to = accountName(inflow.account_id, accounts);
            const amount = exactMoney(inflow.amount, inflow.currency);
            const text = (
              <div>
                <p className="flex flex-wrap justify-between gap-x-3 font-semibold">
                  <span>
                    {from} → {to}
                  </span>
                  <span className="ml-auto tabular-nums">{amount}</span>
                </p>
                <p className="text-muted">
                  Sent {date(outflow.posted_on)},{" "}
                  {outflow.merchant ?? "unnamed"}. Received{" "}
                  {date(inflow.posted_on)}, {inflow.merchant ?? "unnamed"}.
                </p>
              </div>
            );
            return (
              <li
                data-question={key}
                key={key}
                className="py-3 text-sm leading-6"
              >
                {answers ? (
                  <TransferChoice
                    {...stands}
                    label={`${amount} from ${from} to ${to}, sent ${date(outflow.posted_on)}`}
                    save={answers.answered[key]?.save}
                    onAnswer={(accepted) => void answers.answer(pair, accepted)}
                  >
                    {text}
                  </TransferChoice>
                ) : (
                  text
                )}
              </li>
            );
          })}
          {review.cards.map((row) => {
            const card = row.unlinked_card;
            const name = row.merchant ?? "Unknown merchant";
            if (!card) return null;
            return (
              <li data-question={row.id} key={row.id} className="py-1">
                <details className="group/card">
                  <summary className={summary}>
                    <span className="min-w-0 text-sm font-semibold">
                      {name} · {card.payments}{" "}
                      {card.payments === 1 ? "payment" : "payments"}
                    </span>
                    <ChevronRight
                      aria-hidden
                      size={18}
                      className="shrink-0 group-open/card:rotate-90"
                    />
                  </summary>
                  {onAnswerCard && (
                    <UnlinkedCardChoice
                      className="mb-2"
                      card={card}
                      name={name}
                      save={saves[row.id]}
                      onAnswer={(counted, payments) =>
                        void answerCard(row.id, counted, payments)
                      }
                    />
                  )}
                </details>
              </li>
            );
          })}
        </ul>
        {counted && (
          <p role="status" className="mt-2 text-sm text-muted">
            Saved. You can take it back in a payment’s details.
          </p>
        )}
      </details>
    </section>
  );
}

/** Keep the count and the list on the same reading during the short exit. */
export function useReviewQueue<T extends Questions>(
  latest: T | null | undefined,
  answered: TransferAnswers["answered"] = {},
) {
  const [shown, setShown] = useState(latest);
  const place = useRef<HTMLDivElement>(null);
  const kept = useRef(answered);
  useLayoutEffect(() => {
    kept.current = answered;
  });
  useLayoutEffect(() => {
    if (latest === shown) return;
    // Cancel a pending commit when a newer review arrives.
    function commit() {
      let current = true;
      queueMicrotask(() => {
        if (current) setShown(latest);
      });
      return () => {
        current = false;
      };
    }
    const rows = Array.from(
      place.current?.querySelectorAll<HTMLElement>("[data-question]") ?? [],
    );
    const remaining = new Set([
      ...(latest?.transfers.map(keyOf) ?? []),
      ...(latest?.cards.map((card) => card.id) ?? []),
      ...Object.entries(kept.current).flatMap(([key, entry]) =>
        refused(entry) ? [key] : [],
      ),
    ]);
    const removed = rows.filter((row) => !remaining.has(row.dataset.question!));
    if (!latest || !removed.length || !place.current?.getClientRects().length) {
      return commit();
    }
    const active = rows.findIndex((row) =>
      row.contains(document.activeElement),
    );
    if (active >= 0 && removed.includes(rows[active])) {
      const next = [
        ...rows.slice(active + 1),
        ...rows.slice(0, active).reverse(),
      ].find((row) => !removed.includes(row));
      next
        ?.querySelector<HTMLElement>("summary, button")
        ?.focus({ preventScroll: true });
    }
    if (!window.matchMedia("(prefers-reduced-motion: no-preference)").matches) {
      return commit();
    }
    const duration = 200;
    const animations: Animation[] = [];
    let offset = 0;
    for (const row of rows) {
      if (removed.includes(row)) {
        row.inert = true;
        animations.push(
          row.animate([{ opacity: 1 }, { opacity: 0 }], {
            duration: 100,
            fill: "forwards",
          }),
        );
        offset += row.offsetHeight;
      } else if (offset) {
        animations.push(
          row.animate(
            [
              { transform: "translateY(0)" },
              { transform: "translateY(-" + offset + "px)" },
            ],
            { duration, easing: "cubic-bezier(.16,1,.3,1)", fill: "forwards" },
          ),
        );
      }
    }
    const timer = window.setTimeout(() => setShown(latest), duration);
    return () => {
      clearTimeout(timer);
      animations.forEach((animation) => animation.cancel());
      removed.forEach((row) => {
        row.inert = false;
      });
    };
  }, [latest, shown]);
  return { open: shown, place };
}
