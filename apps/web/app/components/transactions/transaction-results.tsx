"use client";

import {
  useEffect,
  useId,
  useRef,
  type ReactNode,
  type RefObject,
} from "react";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  CircleCheck,
  Clock,
  TriangleAlert,
} from "lucide-react";
import {
  displayRows,
  rowCategory,
  transactionSign,
  TransactionSign,
  TransactionAmount,
  type DisplayRow,
} from "./transaction-sign";
import { AutoMark, CategoryIcon } from "../category";
import type { ExplorerState } from "./transaction-explorer.state";
import { DownloadControl } from "./download-control";
import { FilteredTotals } from "./filtered-totals";
import { RepeatMark, type Repeats } from "./repeats";
import {
  describeActiveFilters,
  type ActiveFilter,
} from "./transactions.filters";
import {
  accountName,
  categoryLabel,
  countTransactions,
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
import type {
  DownloadTransactions,
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

interface Labels {
  accounts: readonly TransactionAccountOption[] | null;
  categories: readonly TransactionCategoryOption[];
}

/** What the rows offer besides their details. */
interface RowActions {
  /** Without it, a category can only be changed in the details. */
  onChangeCategory?: (transaction: TransactionRecord) => void;
  /** While several are being chosen. */
  selection?: {
    ids: ReadonlySet<string>;
    /** No more fit. */
    full: boolean;
    onToggle: (id: string) => void;
  };
}

/** Moves between accounts, also possible ones, are changed in their details. */
export function canChangeHere(transaction: TransactionRecord): boolean {
  const { exclusion, transfers, unlinkedCard } = transaction;
  const category = effectiveCategory(transaction);
  return (
    exclusion?.kind !== "internal_transfer" &&
    exclusion?.kind !== "card_payment" &&
    // One that is pending or left out has that as its reason instead.
    category !== "transfer" &&
    category !== "card_payment" &&
    !unlinkedCard &&
    !transfers?.some(({ state }) => state !== "separate")
  );
}

export interface TransactionResultsProps extends Labels, RowActions {
  state: ExplorerState;
  importLink?: ReactNode;
  recurringOnly?: boolean;
  repeats?: Repeats;
  /** Receives focus when the control that had it goes away. */
  headingRef?: RefObject<HTMLHeadingElement | null>;
  onOpen: (transaction: TransactionRecord) => void;
  onLoadMore: () => void;
  onRetry: () => void;
  /** Reads the rows on screen and the totals again. */
  onRefresh?: () => void;
  onRemoveFilter: (filter: ActiveFilter) => void;
  onClearFilters: () => void;
  onDownload?: DownloadTransactions;
}

// Whole class names, because Tailwind only finds those.
const columns =
  "lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_minmax(0,1fr)_11.5rem]";
/** Below lg these columns, and why it does not count, are one text under the merchant. */
const column = "max-lg:sr-only";

function TransactionRow({
  other,
  transaction,
  accounts,
  categories,
  onOpen,
  repeats,
  onChangeCategory,
  selection,
}: Labels &
  RowActions &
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
  const transfer =
    transaction.exclusion?.kind === "internal_transfer" ||
    transaction.exclusion?.kind === "card_payment";
  const account =
    other && sign ? (
      <span className="block text-muted">{sign.label}</span>
    ) : (
      accountName(transaction.accountId, accounts)
    );
  const change =
    onChangeCategory && !selection && !other && canChangeHere(transaction)
      ? () => onChangeCategory(transaction)
      : undefined;
  const chosen = selection?.ids.has(transaction.id) ?? false;
  const icon = (
    <CategoryIcon
      category={transfer ? "transfer" : category}
      categories={categories}
    />
  );
  return (
    <tr
      role="row"
      className={`relative grid ${selection ? "scroll-mb-40" : ""} ${chosen ? "bg-soft" : "hover:bg-page"} grid-cols-[minmax(0,1fr)_fit-content(46%)] items-center gap-x-2 lg:gap-x-4 -mx-3 px-3 py-3 [overflow-wrap:anywhere] border-b border-ink/8 last:border-0 lg:min-h-16 lg:py-2 ${columns}`}
    >
      <td role="cell" id={`${id}-date`} className="sr-only">
        <time dateTime={transaction.date}>{date}</time>
      </td>
      <td
        role="cell"
        className="flex min-w-0 items-start gap-2 lg:items-center lg:gap-3"
      >
        {selection ? (
          // The whole row ticks it, except the merchant, which still opens it.
          <label className="grid size-10 shrink-0 cursor-pointer place-items-center after:absolute after:inset-0">
            <span className="sr-only">
              Select {transaction.merchant ?? "Unknown merchant"}
            </span>
            <input
              type="checkbox"
              checked={chosen}
              disabled={selection.full && !chosen}
              aria-describedby={`${id}-amount ${id}-date ${id}-category`}
              onChange={() => selection.onToggle(transaction.id)}
              className="relative z-10 size-5 cursor-pointer accent-action focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed"
            />
          </label>
        ) : change ? (
          <>
            <button
              type="button"
              aria-label={`Change category, ${label}, ${transaction.merchant ?? "Unknown merchant"}`}
              aria-haspopup="dialog"
              onClick={(event) => {
                event.currentTarget.focus();
                change();
              }}
              className="relative z-10 cursor-pointer rounded-xl after:absolute after:-inset-1 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink lg:hidden"
            >
              {icon}
            </button>
            <span className="max-lg:hidden">{icon}</span>
          </>
        ) : (
          icon
        )}
        <div className="min-w-0">
          <button
            type="button"
            data-transaction-id={transaction.id}
            aria-haspopup="dialog"
            aria-describedby={`${id}-amount ${id}-date ${id}-category ${id}-marks ${id}-account${sign && !other ? ` ${id}-sign` : ""}`}
            onClick={(event) => {
              // Safari does not focus a clicked button, and the dialog returns focus here.
              event.currentTarget.focus();
              onOpen(transaction);
            }}
            className={`${sign ? "text-muted" : ""} cursor-pointer text-left font-semibold after:absolute focus-visible:outline-none focus-visible:after:rounded-xl focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ink ${selection ? "relative z-10 underline underline-offset-4 after:-inset-x-1 after:-inset-y-2.5" : "after:inset-0"}`}
          >
            {transaction.merchant ?? "Unknown merchant"}
          </button>
          <p aria-hidden="true" className="text-sm text-muted lg:hidden">
            {shortLabel}
            {shortLabel && automatic ? (
              <>
                {" "}
                <AutoMark />
              </>
            ) : null}
            {repeat && (
              <>
                {" · "}
                <RepeatMark payment={repeat} />
              </>
            )}
            {shortLabel && !other && " · "}
            {account}
          </p>
          {sign && !other && (
            <span id={`${id}-sign`}>
              {transfer ? (
                <span className="block text-sm text-muted">{sign.label}</span>
              ) : (
                <TransactionSign sign={sign} />
              )}
            </span>
          )}
        </div>
      </td>
      <td role="cell" className={`${column} text-sm`}>
        {change ? (
          <button
            type="button"
            aria-label={`Change category, ${label}, ${transaction.merchant ?? "Unknown merchant"}`}
            aria-haspopup="dialog"
            onClick={(event) => {
              event.currentTarget.focus();
              change();
            }}
            className="group/category relative z-10 -mx-2 inline-flex min-h-11 cursor-pointer items-center gap-1 rounded-xl px-2 text-left hover:bg-soft focus-visible:outline-2 focus-visible:outline-ink max-lg:hidden"
          >
            <span id={`${id}-category`}>{label}</span>
            <ChevronDown
              aria-hidden
              size={14}
              className="shrink-0 text-muted"
            />
          </button>
        ) : (
          <span id={`${id}-category`}>{label}</span>
        )}{" "}
        <span id={`${id}-marks`}>
          {automatic ? <AutoMark /> : null}{" "}
          {repeat && (
            <span className="text-sm text-muted">
              <RepeatMark payment={repeat} />
            </span>
          )}
        </span>
      </td>
      <td role="cell" id={`${id}-account`} className={`${column} text-sm`}>
        {account}
      </td>
      <td
        role="cell"
        id={`${id}-amount`}
        className={`relative pointer-events-none pr-4 text-right tabular-nums ${sign ? "font-normal text-muted" : "font-semibold"}`}
      >
        <TransactionAmount transaction={transaction} moved={!!other} />
        <ChevronRight
          aria-hidden
          size={14}
          className="absolute right-0 top-1/2 -translate-y-1/2 text-muted"
        />
      </td>
    </tr>
  );
}

function TransactionSection({
  title,
  note,
  items,
  ...rowProps
}: Labels &
  RowActions & {
    title: "Posted" | "Pending";
    note?: string;
    items: readonly DisplayRow[];
    repeats?: Repeats;
    onOpen: (transaction: TransactionRecord) => void;
  }) {
  const headingId = useId();
  if (items.length === 0) return null;
  const Status = title === "Pending" ? Clock : CircleCheck;
  return (
    <section aria-labelledby={headingId} className={TILE_CLASS}>
      <h3 id={headingId} className="sr-only">
        {title}
      </h3>
      {note ? <p className="text-sm leading-6 text-muted">{note}</p> : null}
      {/* The roles stay when the rows are laid out as grids. */}
      <table role="table" aria-labelledby={headingId} className="block w-full">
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
                  className="font-normal first:sr-only last:pr-4 last:text-right"
                >
                  {name}
                </th>
              ),
            )}
          </tr>
        </thead>
        {Array.from(
          Map.groupBy(items, ({ transaction }) => transaction.date),
          ([day, rows]) => (
            <tbody key={day} role="rowgroup" className="block [&+tbody]:pt-4">
              <tr role="row" className="block">
                <th
                  role="rowheader"
                  scope="rowgroup"
                  colSpan={5}
                  className="block py-1 text-left text-sm font-semibold text-muted tabular-nums"
                >
                  <Status
                    aria-hidden
                    size={14}
                    className="mr-1 inline align-[-2px]"
                  />
                  <time dateTime={day}>{formatTransactionDate(day)}</time> ·{" "}
                  {title}
                </th>
              </tr>
              {rows.map((row) => (
                <TransactionRow
                  key={row.transaction.id}
                  {...row}
                  {...rowProps}
                />
              ))}
            </tbody>
          ),
        )}
      </table>
    </section>
  );
}

export function PendingTransactions({
  announce = true,
}: {
  announce?: boolean;
}) {
  return (
    <div className="space-y-4">
      <p role={announce ? "status" : undefined} className="min-h-28">
        Loading transactions…
      </p>
      <LoadingRows />
    </div>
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

function summarize(state: ExplorerState, recurringOnly: boolean): string {
  if (state.phase === "loading") return "Loading transactions…";
  if (state.phase === "failed") return "Transactions did not load.";
  if (state.more === "loading") return "Loading more transactions…";
  const count = state.items.length;
  const missing = state.coverageGaps.length > 0;
  if (recurringOnly) {
    const found =
      count === 1
        ? "1 recurring transaction"
        : `${count} recurring transactions`;
    return state.nextCursor === null
      ? found
      : found + ". Load more to keep looking.";
  }
  if (count === 0) {
    return state.nextCursor === null
      ? "Showing 0 transactions."
      : "Nothing to show yet. Load more to keep looking.";
  }
  const matches = state.totals?.matches ?? 0;
  if (state.nextCursor !== null && matches > count)
    return `Showing ${count} of ${countTransactions(matches)}.`;
  const shown = `${count} ${count === 1 ? "transaction" : "transactions"}`;
  return state.nextCursor === null
    ? missing
      ? `Showing ${shown}. Some may be missing.`
      : `Showing all ${shown}.`
    : `Showing ${shown}. More are available.`;
}

export function TransactionResults({
  state: loaded,
  importLink,
  recurringOnly = false,
  accounts,
  categories,
  headingRef,
  onOpen,
  onLoadMore,
  onRetry,
  onRefresh,
  onRemoveFilter,
  onClearFilters,
  onDownload,
  repeats,
  onChangeCategory,
  selection,
}: TransactionResultsProps) {
  const headingId = useId();
  // Keep the cursor and coverage of the server query while narrowing the visible rows.
  const state = recurringOnly
    ? { ...loaded, items: loaded.items.filter((item) => repeats?.has(item.id)) }
    : loaded;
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
    onChangeCategory,
    selection,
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
      <div className="flex flex-wrap items-center gap-x-2 gap-y-3">
        <div className="grow max-sm:basis-full">
          <h2
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="w-fit rounded-md font-bold text-2xl tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
          >
            Results
          </h2>
          <p role="status" className="mt-1 text-sm text-muted">
            {summarize(state, recurringOnly)}
            {moves > 0 &&
              state.more !== "loading" &&
              (moves === 1
                ? " 1 move between your accounts is one row."
                : ` ${moves} moves between your accounts are one row each.`)}
          </p>
        </div>
        {importLink}
        {onDownload ? (
          <DownloadControl
            filters={state.applied}
            hasResults={!isEmpty && state.phase !== "failed"}
            onDownload={onDownload}
          />
        ) : null}
      </div>

      {/* They are of every match, and "Recurring" picks among the loaded rows. */}
      <FilteredTotals
        state={state}
        hidden={recurringOnly || activeFilters.length === 0}
        onRetry={onRefresh}
      />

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
          {recurringOnly ? (
            <h3 className="font-semibold">No matching recurring payments</h3>
          ) : activeFilters.length === 0 ? (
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
        note="Pending amounts and dates can change."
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
