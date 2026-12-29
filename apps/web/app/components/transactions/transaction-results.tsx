"use client";

import { Fragment, useEffect, useId, useRef, type RefObject } from "react";
import { AlertCircle, TriangleAlert } from "lucide-react";
import {
  displayRows,
  rowCategory,
  transactionSign,
  TransactionSign,
  TransactionAmount,
  type DisplayRow,
} from "./transaction-sign";
import { AutoMark, CategoryChip, CategoryIcon } from "../category";
import type { ExplorerState } from "./transaction-explorer.state";
import { DownloadControl } from "./download-control";
import { RepeatMark, type Repeats } from "./repeats";
import {
  describeActiveFilters,
  type ActiveFilter,
} from "./transactions.filters";
import {
  accountName,
  categoryLabel,
  effectiveCategory,
  formatTransactionDate,
  isAutomatic,
  unsavedTransactions,
} from "./transactions.format";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "./transactions.styles";
import { UnlinkedCardChoice } from "./unlinked-card-choice";
import type {
  CardSaveStatus,
  DownloadTransactions,
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

interface Labels {
  accounts: readonly TransactionAccountOption[] | null;
  categories: readonly TransactionCategoryOption[];
}

interface CardQuestions {
  /** By transaction. An answered question stays until the page is left. */
  cardSaves?: Readonly<Record<string, CardSaveStatus>>;
  onAnswerCard?: (
    transaction: TransactionRecord,
    counted: boolean,
    payments: number,
  ) => void;
}

export interface TransactionResultsProps extends Labels, CardQuestions {
  state: ExplorerState;
  repeats?: Repeats;
  /** Receives focus when the control that had it goes away. */
  headingRef?: RefObject<HTMLHeadingElement | null>;
  onOpen: (transaction: TransactionRecord) => void;
  onLoadMore: () => void;
  onRetry: () => void;
  onRemoveFilter: (filter: ActiveFilter) => void;
  onClearFilters: () => void;
  onDownload?: DownloadTransactions;
}

// Whole class names, because Tailwind only finds those.
const columns =
  "lg:grid-cols-[7.5rem_minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_11.5rem]";
/** Below lg these columns, and why it does not count, are one text under the merchant. */
const column = "max-lg:sr-only";

function TransactionRow({
  other,
  transaction,
  accounts,
  categories,
  onOpen,
  repeats,
}: Labels &
  DisplayRow & {
    repeats?: Repeats;
    onOpen: (transaction: TransactionRecord) => void;
  }) {
  const id = useId();
  const sign = transactionSign(transaction, accounts, categories, other);
  const category = effectiveCategory(transaction);
  const automatic = isAutomatic(transaction);
  const date = formatTransactionDate(transaction.date);
  const label = categoryLabel(category, categories);
  // The one line on phones has no room for the same words twice.
  const shortLabel = rowCategory(transaction, categories, sign);
  const repeat = repeats?.get(transaction.id);
  const account =
    other && sign ? (
      <TransactionSign sign={sign} />
    ) : (
      accountName(transaction.accountId, accounts)
    );
  return (
    <tr
      role="row"
      className={`relative grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 -mx-3 px-3 py-3 [overflow-wrap:anywhere] hover:bg-page lg:min-h-16 lg:py-2 has-[+[data-question]]:border-b-0 ${columns}`}
    >
      <td role="cell" id={`${id}-date`} className={`${column} text-sm`}>
        <time dateTime={transaction.date}>{date}</time>
      </td>
      <td role="cell" className="flex min-w-0 items-center gap-3">
        <CategoryIcon category={category} categories={categories} />
        <div className="min-w-0">
          <button
            type="button"
            data-transaction-id={transaction.id}
            aria-haspopup="dialog"
            aria-describedby={`${id}-amount ${id}-date ${id}-category ${id}-account${sign && !other ? ` ${id}-sign` : ""}`}
            onClick={(event) => {
              // Safari does not focus a clicked button, and the dialog returns focus here.
              event.currentTarget.focus();
              onOpen(transaction);
            }}
            className={`${sign ? "text-muted" : ""} cursor-pointer text-left font-semibold after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:rounded-xl focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ink`}
          >
            {transaction.merchant ?? "Unknown merchant"}
          </button>
          <p aria-hidden="true" className="text-sm text-muted lg:hidden">
            {date}
            {shortLabel && ` · ${shortLabel}`}{" "}
            {shortLabel && automatic ? <AutoMark /> : null}
            {repeat && (
              <>
                {" · "}
                <RepeatMark payment={repeat} />
              </>
            )}
            <span className="block">{account}</span>
          </p>
          {sign && !other && (
            <span id={`${id}-sign`}>
              <TransactionSign sign={sign} />
            </span>
          )}
        </div>
      </td>
      <td role="cell" id={`${id}-category`} className={column}>
        <CategoryChip category={category} label={label} />{" "}
        {automatic ? <AutoMark /> : null}{" "}
        {repeat && (
          <span className="text-sm text-muted">
            <RepeatMark payment={repeat} />
          </span>
        )}
      </td>
      <td role="cell" id={`${id}-account`} className={`${column} text-sm`}>
        {account}
      </td>
      <td
        role="cell"
        id={`${id}-amount`}
        className={`text-right tabular-nums ${sign ? "font-normal text-muted" : "font-semibold"}`}
      >
        <TransactionAmount transaction={transaction} moved={!!other} />
      </td>
    </tr>
  );
}

function TransactionSection({
  title,
  note,
  items,
  cardSaves,
  onAnswerCard,
  ...rowProps
}: Labels &
  CardQuestions & {
    title: string;
    note?: string;
    items: readonly DisplayRow[];
    repeats?: Repeats;
    onOpen: (transaction: TransactionRecord) => void;
  }) {
  const headingId = useId();
  if (items.length === 0) return null;
  return (
    <section aria-labelledby={headingId} className={TILE_CLASS}>
      <h3 id={headingId} className="text-xl font-bold tracking-tight">
        {title}
      </h3>
      {note ? <p className="text-sm leading-6 text-muted">{note}</p> : null}
      {/* The roles stay when the rows are laid out as grids. */}
      <table
        role="table"
        aria-labelledby={headingId}
        className="mt-3 block w-full"
      >
        <thead role="rowgroup" className={`${column} lg:block`}>
          <tr
            role="row"
            className={`grid gap-x-4 pb-2 text-left text-sm text-muted ${columns}`}
          >
            {["Date", "Merchant", "Category", "Account", "Amount"].map(
              (name) => (
                <th
                  key={name}
                  role="columnheader"
                  scope="col"
                  className="font-normal last:text-right"
                >
                  {name}
                </th>
              ),
            )}
          </tr>
        </thead>
        <tbody role="rowgroup" className="block divide-y divide-ink/8">
          {items.map(({ transaction, other }) => {
            const { id, merchant, unlinkedCard } = transaction;
            const save = cardSaves?.[id];
            const asks = unlinkedCard?.latest && !unlinkedCard.counted;
            return (
              <Fragment key={id}>
                <TransactionRow
                  transaction={transaction}
                  other={other}
                  {...rowProps}
                />
                {onAnswerCard && (asks || save) ? (
                  <tr
                    role="row"
                    data-question
                    className="-mx-3 block px-3 pb-4"
                  >
                    <td role="cell" aria-colspan={5} className="block">
                      <UnlinkedCardChoice
                        card={unlinkedCard}
                        name={merchant ?? "this payment"}
                        save={save}
                        onAnswer={(counted, payments) =>
                          onAnswerCard(transaction, counted, payments)
                        }
                      />
                    </td>
                  </tr>
                ) : null}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

function LoadingRows() {
  const bar = "rounded-full bg-ink/10 motion-safe:animate-pulse";
  return (
    <div aria-hidden="true" className={`${TILE_CLASS} divide-y divide-ink/8`}>
      {[0, 1, 2, 3, 4, 5].map((row) => (
        <div key={row} className="flex min-h-16 items-center gap-3 py-3">
          <div className="size-10 shrink-0 rounded-xl bg-ink/10 motion-safe:animate-pulse" />
          <div className="min-w-0 flex-1 space-y-2">
            <div className={`h-4 w-40 max-w-full ${bar}`} />
            <div className={`h-3 w-56 max-w-full ${bar}`} />
          </div>
          <div className={`h-4 w-20 ${bar}`} />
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
  const missing = state.coverageGaps.length > 0;
  if (count === 0) {
    return state.nextCursor === null
      ? "Showing 0 transactions."
      : "Nothing to show yet. Load more to keep looking.";
  }
  const shown = `${count} ${count === 1 ? "transaction" : "transactions"}`;
  return state.nextCursor === null
    ? missing
      ? `Showing ${shown}. Some may be missing.`
      : `Showing all ${shown}.`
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
  onDownload,
  cardSaves,
  onAnswerCard,
  repeats,
}: TransactionResultsProps) {
  const headingId = useId();
  const activeFilters = describeActiveFilters(
    state.applied,
    accounts,
    categories,
  );
  const rows = displayRows(state.items);
  const moves = state.items.length - rows.length;
  const rowProps = {
    accounts,
    categories,
    repeats,
    onOpen,
    cardSaves,
    onAnswerCard,
  };
  const isEmpty =
    state.phase === "ready" &&
    state.items.length === 0 &&
    state.nextCursor === null;

  // The last page removes "Load more". Carry its focus on to the first new row.
  const listRef = useRef<HTMLElement>(null);
  const firstNewIndexRef = useRef<number | null>(null);
  useEffect(() => {
    if (state.phase !== "ready") firstNewIndexRef.current = null;
    if (firstNewIndexRef.current === null || state.nextCursor !== null) return;
    const start = firstNewIndexRef.current;
    firstNewIndexRef.current = null;
    if (document.activeElement !== document.body) return;
    for (const item of state.items.slice(start)) {
      const row = listRef.current?.querySelector<HTMLElement>(
        `[data-transaction-id="${CSS.escape(item.id)}"]`,
      );
      if (row) {
        row.focus();
        return;
      }
    }
    headingRef?.current?.focus();
  }, [state.phase, state.nextCursor, state.items, headingRef]);

  return (
    <section
      ref={listRef}
      aria-labelledby={headingId}
      aria-busy={state.phase === "loading" || state.more === "loading"}
      className="space-y-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <div>
          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-md font-bold text-2xl tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
          >
            Results
          </h2>
          <p role="status" className="mt-1 text-sm text-muted">
            {summarize(state)}
            {moves > 0 &&
              state.more !== "loading" &&
              (moves === 1
                ? " 1 move between your accounts is one row."
                : ` ${moves} moves between your accounts are one row each.`)}
          </p>
        </div>
        {onDownload ? (
          <DownloadControl
            filters={state.applied}
            hasResults={!isEmpty && state.phase !== "failed"}
            onDownload={onDownload}
          />
        ) : null}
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
                  {gap.accountId === null
                    ? "An account that was not added here"
                    : accountName(gap.accountId, accounts)}
                  : {unsavedTransactions(gap.count)}
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}

      {isEmpty ? (
        <div className={TILE_CLASS}>
          {activeFilters.length === 0 ? (
            <>
              <h3 className="text-lg font-semibold text-ink">
                No transactions yet
              </h3>
              <p className="mt-2 text-sm leading-6 text-muted">
                {state.coverageGaps.length > 0
                  ? "None of the transactions from your bank could be saved."
                  : "Transactions appear here once an account has activity."}
              </p>
            </>
          ) : (
            <>
              <h3 className="text-lg font-semibold text-ink">
                No matching transactions
              </h3>
              <p className="mt-2 text-sm leading-6 text-muted">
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
        items={rows.filter(
          ({ transaction }) => transaction.status === "pending",
        )}
        {...rowProps}
      />
      <TransactionSection
        title="Posted"
        items={rows.filter(
          ({ transaction }) => transaction.status === "posted",
        )}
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
