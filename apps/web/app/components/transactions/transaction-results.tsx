"use client";

import { useEffect, useId, useRef, type RefObject } from "react";
import { AlertCircle, TriangleAlert } from "lucide-react";
import type { ExplorerState } from "./transaction-explorer.state";
import {
  describeActiveFilters,
  effectiveCategory,
  type ActiveFilter,
} from "./transactions.filters";
import {
  accountName,
  amountDirection,
  categoryLabel,
  describeExclusion,
  formatTransactionAmount,
  formatTransactionDate,
} from "./transactions.format";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import type {
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

interface Labels {
  accounts: readonly TransactionAccountOption[];
  categories: readonly TransactionCategoryOption[];
}

export interface TransactionResultsProps extends Labels {
  state: ExplorerState;
  /** Receives focus when the control that had it goes away. */
  headingRef?: RefObject<HTMLHeadingElement | null>;
  onOpen: (transaction: TransactionRecord) => void;
  onLoadMore: () => void;
  onRetry: () => void;
  onRemoveFilter: (filter: ActiveFilter) => void;
  onClearFilters: () => void;
}

export function TransactionAmount({
  transaction,
}: {
  transaction: TransactionRecord;
}) {
  const formatted = formatTransactionAmount(
    transaction.amount,
    transaction.currency,
  );
  if (formatted === null) return <span>Amount unavailable</span>;
  const direction = amountDirection(transaction.amount);
  return (
    <>
      {direction === "none" ? null : (
        <span className="sr-only">
          {direction === "in" ? "Money in " : "Money out "}
        </span>
      )}
      {formatted}
    </>
  );
}

function TransactionRow({
  transaction,
  accounts,
  categories,
  onOpen,
}: Labels & {
  transaction: TransactionRecord;
  onOpen: (transaction: TransactionRecord) => void;
}) {
  const id = useId();
  const exclusion = describeExclusion(transaction, accounts);
  return (
    <li className="relative px-4 py-3.5 [overflow-wrap:anywhere] hover:bg-[#f4f7f2] sm:px-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <button
          type="button"
          data-transaction-id={transaction.id}
          aria-haspopup="dialog"
          aria-describedby={`${id}-amount ${id}-meta ${exclusion ? `${id}-exclusion` : ""}`.trim()}
          onClick={(event) => {
            // Safari does not focus a clicked button, and the dialog returns focus here.
            event.currentTarget.focus();
            onOpen(transaction);
          }}
          className="min-w-0 cursor-pointer text-left text-base font-medium text-[#163e34] after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:rounded-xl focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-[#163e34]"
        >
          {transaction.merchant}
        </button>
        <p
          id={`${id}-amount`}
          className="ml-auto text-right text-base font-medium tabular-nums"
        >
          <TransactionAmount transaction={transaction} />
        </p>
      </div>
      <p id={`${id}-meta`} className="mt-1 text-sm text-[#496359]">
        <time dateTime={transaction.date}>
          {formatTransactionDate(transaction.date)}
        </time>
        {" · "}
        {categoryLabel(effectiveCategory(transaction), categories)}
        {" · "}
        {accountName(transaction.accountId, accounts)}
      </p>
      {exclusion ? (
        <p
          id={`${id}-exclusion`}
          className="mt-2 text-sm leading-6 text-[#38544b]"
        >
          <span className="mr-2 rounded-full bg-[#e6eee4] px-2.5 py-0.5 text-xs font-medium text-[#163e34]">
            Not counted
          </span>
          {exclusion}
        </p>
      ) : null}
    </li>
  );
}

function TransactionSection({
  title,
  note,
  items,
  ...rowProps
}: Labels & {
  title: string;
  note?: string;
  items: readonly TransactionRecord[];
  onOpen: (transaction: TransactionRecord) => void;
}) {
  const headingId = useId();
  if (items.length === 0) return null;
  return (
    <section aria-labelledby={headingId}>
      <h3 id={headingId} className="text-lg font-medium text-[#163e34]">
        {title}
      </h3>
      {note ? <p className="mt-1 text-sm text-[#496359]">{note}</p> : null}
      <ul className="mt-3 divide-y divide-black/8 overflow-hidden rounded-3xl border border-black/10 bg-white">
        {items.map((transaction) => (
          <TransactionRow
            key={transaction.id}
            transaction={transaction}
            {...rowProps}
          />
        ))}
      </ul>
    </section>
  );
}

function LoadingRows() {
  return (
    <div
      aria-hidden="true"
      className="divide-y divide-black/8 rounded-3xl border border-black/10 bg-white"
    >
      {[0, 1, 2, 3].map((row) => (
        <div key={row} className="flex justify-between gap-6 px-5 py-4">
          <div className="min-w-0 flex-1 space-y-2">
            <div className="h-4 w-40 max-w-full rounded-full bg-[#cfe0cc] motion-safe:animate-pulse" />
            <div className="h-3 w-56 max-w-full rounded-full bg-[#d8e6d5] motion-safe:animate-pulse" />
          </div>
          <div className="h-4 w-20 shrink-0 rounded-full bg-[#cfe0cc] motion-safe:animate-pulse" />
        </div>
      ))}
    </div>
  );
}

function summarize(state: ExplorerState): string {
  if (state.phase === "loading") return "Loading transactions…";
  if (state.phase === "failed") return "Transactions did not load.";
  if (state.more === "loading") return "Loading more transactions…";
  const count = state.items.length;
  if (count === 0) {
    return state.nextCursor === null
      ? "Showing 0 transactions."
      : "Nothing to show yet. Load more to keep looking.";
  }
  const shown = `${count} ${count === 1 ? "transaction" : "transactions"}`;
  return state.nextCursor === null
    ? `Showing all ${shown}.`
    : `Showing ${shown}. More are available.`;
}

export function TransactionResults({
  state,
  accounts,
  categories,
  headingRef,
  onOpen,
  onLoadMore,
  onRetry,
  onRemoveFilter,
  onClearFilters,
}: TransactionResultsProps) {
  const headingId = useId();
  const activeFilters = describeActiveFilters(
    state.applied,
    accounts,
    categories,
  );
  const rowProps = { accounts, categories, onOpen };

  // The last page removes "Load more". Carry its focus on to the first new row.
  const listRef = useRef<HTMLElement>(null);
  const firstNewIndexRef = useRef<number | null>(null);
  useEffect(() => {
    if (state.phase !== "ready") firstNewIndexRef.current = null;
    if (firstNewIndexRef.current === null || state.nextCursor !== null) return;
    const firstNew = state.items[firstNewIndexRef.current];
    firstNewIndexRef.current = null;
    if (document.activeElement !== document.body) return;
    const row = firstNew
      ? listRef.current?.querySelector<HTMLElement>(
          `[data-transaction-id="${CSS.escape(firstNew.id)}"]`,
        )
      : null;
    (row ?? headingRef?.current)?.focus();
  }, [state.phase, state.nextCursor, state.items, headingRef]);

  return (
    <section
      ref={listRef}
      aria-labelledby={headingId}
      aria-busy={state.phase === "loading" || state.more === "loading"}
      className="space-y-5"
    >
      <div>
        <h2
          id={headingId}
          ref={headingRef}
          tabIndex={-1}
          className="w-fit rounded-md font-serif text-2xl tracking-tight text-[#163e34] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#163e34]"
        >
          Results
        </h2>
        <p role="status" className="mt-1 text-sm text-[#496359]">
          {summarize(state)}
        </p>
      </div>

      {state.phase === "loading" ? <LoadingRows /> : null}

      {state.phase === "failed" ? (
        <div className="space-y-4">
          <p role="alert" className={ERROR_BOX_CLASS}>
            <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
            {state.error}
          </p>
          <button
            type="button"
            onClick={onRetry}
            className={PRIMARY_BUTTON_CLASS}
          >
            Try again
          </button>
        </div>
      ) : null}

      {state.coverageGaps.length > 0 ? (
        <div className={NOTICE_BOX_CLASS}>
          <TriangleAlert size={18} className="mt-0.5 shrink-0" aria-hidden />
          <div className="min-w-0 [overflow-wrap:anywhere]">
            <p className="font-medium">Some transactions may be missing</p>
            <ul>
              {state.coverageGaps.map((gap) => (
                <li key={gap.accountId}>
                  {accountName(gap.accountId, accounts)}:{" "}
                  {gap.lastUpdatedDate
                    ? `last updated ${formatTransactionDate(gap.lastUpdatedDate)}`
                    : "last update unknown"}
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}

      {state.phase === "ready" &&
      state.items.length === 0 &&
      state.nextCursor === null ? (
        <div className="rounded-3xl border border-black/10 bg-white p-5 sm:p-6">
          {activeFilters.length === 0 ? (
            <>
              <h3 className="text-lg font-medium text-[#163e34]">
                No transactions yet
              </h3>
              <p className="mt-2 text-sm leading-6 text-[#38544b]">
                Transactions appear here once an account has activity.
              </p>
            </>
          ) : (
            <>
              <h3 className="text-lg font-medium text-[#163e34]">
                No matching transactions
              </h3>
              <p className="mt-2 text-sm leading-6 text-[#38544b]">
                Try part of the merchant name, or remove a filter to widen the
                results.
              </p>
              <ul className="mt-4 flex flex-wrap gap-2">
                {activeFilters.map((filter) => (
                  <li key={filter.name} className="min-w-0">
                    <button
                      type="button"
                      onClick={() => onRemoveFilter(filter)}
                      className={`${SECONDARY_BUTTON_CLASS} max-w-full text-left [overflow-wrap:anywhere]`}
                    >
                      Remove {filter.name}: {filter.value}
                    </button>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                onClick={onClearFilters}
                className={`${PRIMARY_BUTTON_CLASS} mt-4`}
              >
                Clear all filters
              </button>
            </>
          )}
        </div>
      ) : null}

      <TransactionSection
        title="Pending"
        note="Not final yet. The amount or date can change when it posts."
        items={state.items.filter((item) => item.status === "pending")}
        {...rowProps}
      />
      <TransactionSection
        title="Posted"
        items={state.items.filter((item) => item.status === "posted")}
        {...rowProps}
      />

      {state.more === "failed" ? (
        <p role="alert" className={ERROR_BOX_CLASS}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {state.moreError}
        </p>
      ) : null}
      {state.nextCursor !== null ? (
        <button
          type="button"
          aria-disabled={state.more === "loading"}
          onClick={() => {
            firstNewIndexRef.current = state.items.length;
            onLoadMore();
          }}
          className={`${SECONDARY_BUTTON_CLASS} w-full sm:w-auto`}
        >
          {state.more === "loading"
            ? "Loading more…"
            : state.more === "failed"
              ? "Try loading more again"
              : "Load more"}
        </button>
      ) : null}
    </section>
  );
}
