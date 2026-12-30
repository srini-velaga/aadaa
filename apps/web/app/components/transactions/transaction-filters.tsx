"use client";

import { useId, useState } from "react";
import { ChevronDown, ChevronUp, Search, X } from "lucide-react";
import {
  UNCATEGORIZED_FILTER,
  UNFINISHED_DATE,
  describeActiveFilters,
  EMPTY_TRANSACTION_FILTERS,
  isUnfinishedDate,
  type DateProblem,
} from "./transactions.filters";
import {
  ACTIVE_PILL_CLASS,
  IDLE_PILL_CLASS,
  PILL_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import type {
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionFilters,
} from "./transactions.types";

export interface TransactionFiltersFormProps {
  /** Values as typed, which may be ahead of the applied query. */
  filters: TransactionFilters;
  accounts: readonly TransactionAccountOption[] | null;
  categories: readonly TransactionCategoryOption[];
  /** Shown once typing pauses, so a half-typed date is not reported as wrong. */
  dateProblem: DateProblem | null;
  /** Change this to make the date fields show the current filters again. */
  dateFieldsKey: number;
  onChange: (change: Partial<TransactionFilters>) => void;
  /** Enter was pressed, so apply typed values now. */
  onSubmit: () => void;
  /** From a button that disappears when used. The focus has to go somewhere. */
  onRemove: (change: Partial<TransactionFilters>) => void;
}

/**
 * Keeps its own text, because setting a value would erase a partly typed date.
 * Give it a new key to show a different value.
 */
function DateInput({
  id,
  value,
  onChange,
  errorId,
  className,
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  errorId?: string;
  className: string;
}) {
  const [initialValue] = useState(value);
  // A partly filled field already reads as empty, so filling in or erasing its
  // other parts sends no change event. Reading on key up and blur catches those.
  const read = ({ currentTarget }: { currentTarget: HTMLInputElement }) => {
    const next = currentTarget.validity.badInput
      ? UNFINISHED_DATE
      : currentTarget.value;
    // Repeat an unfinished date, so each key restarts the wait before it is reported.
    if (next !== value || next === UNFINISHED_DATE) onChange(next);
  };
  return (
    <input
      id={id}
      type="date"
      // Limits the year to four digits.
      max="9999-12-31"
      defaultValue={initialValue}
      // Keeps the browser from restoring a date that is not applied.
      autoComplete="off"
      onChange={read}
      onKeyUp={read}
      onBlur={read}
      aria-invalid={errorId !== undefined}
      aria-describedby={errorId}
      className={className}
    />
  );
}

/**
 * Search stays visible on small screens. The remaining filters
 * fold behind a button that counts the active ones, so none is hidden silently.
 */
export function TransactionFiltersForm({
  filters,
  accounts,
  categories,
  dateProblem,
  dateFieldsKey,
  onChange,
  onSubmit,
  onRemove,
}: TransactionFiltersFormProps) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const active = describeActiveFilters(filters, accounts, categories);
  const foldedCount = active.filter((filter) => filter.folded).length;
  const dateErrorId = `${id}-date-error`;
  const dateField = (name: "dateFrom" | "dateTo") => {
    const invalid =
      dateProblem === "reversed" ||
      (dateProblem === "unfinished" && isUnfinishedDate(filters[name]));
    return {
      value: filters[name],
      onChange: (value: string) => onChange({ [name]: value }),
      errorId: invalid ? dateErrorId : undefined,
    };
  };

  const pill = (value: string | number) =>
    `${PILL_CLASS} ${value ? ACTIVE_PILL_CLASS : IDLE_PILL_CLASS}`;

  return (
    <form
      role="search"
      noValidate
      aria-label="Filter transactions"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      <div className="flex flex-wrap gap-2">
        <div className="relative min-w-0 flex-1 sm:grow sm:basis-48">
          <label htmlFor={`${id}-search`} className="sr-only">
            Search
          </label>
          <Search
            size={18}
            aria-hidden
            className="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2"
          />
          <input
            id={`${id}-search`}
            type="search"
            autoComplete="off"
            placeholder="Search merchants"
            maxLength={100}
            value={filters.search}
            onChange={(event) => onChange({ search: event.target.value })}
            className={`${pill(filters.search.trim())} w-full pl-11`}
          />
        </div>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={`${id}-more`}
          onClick={() => setOpen((previous) => !previous)}
          className={`${pill(foldedCount)} inline-flex items-center gap-1 cursor-pointer sm:hidden`}
        >
          {foldedCount > 0 ? `Filters ${foldedCount}` : "Filters"}
          {open ? (
            <ChevronUp size={16} aria-hidden />
          ) : (
            <ChevronDown size={16} aria-hidden />
          )}
        </button>

        <div
          id={`${id}-more`}
          className={`${open ? "contents" : "hidden"} *:max-sm:basis-full sm:contents`}
        >
          <label htmlFor={`${id}-account`} className="sr-only">
            Account
          </label>
          <select
            id={`${id}-account`}
            disabled={accounts === null}
            value={filters.accountId}
            onChange={(event) => onChange({ accountId: event.target.value })}
            className={`${pill(filters.accountId)} max-w-full grow sm:max-w-44 sm:grow-0`}
          >
            {accounts === null ? (
              <option value={filters.accountId}>Accounts unavailable</option>
            ) : (
              <option value="">All accounts</option>
            )}
            {accounts &&
            filters.accountId &&
            !accounts.some((account) => account.id === filters.accountId) ? (
              <option value={filters.accountId}>Unknown account</option>
            ) : null}
            {accounts?.map((account) => (
              <option key={account.id} value={account.id}>
                {account.name}
              </option>
            ))}
          </select>

          {(
            [
              ["dateFrom", "From", "pl-16"],
              ["dateTo", "To", "pl-11"],
            ] as const
          ).map(([name, label, room]) => (
            <div key={name} className="relative">
              <label
                htmlFor={`${id}-${name}`}
                className="pointer-events-none absolute top-1/2 left-4 -translate-y-1/2 text-sm text-ink"
              >
                {label}
              </label>
              <DateInput
                key={dateFieldsKey}
                id={`${id}-${name}`}
                className={`${pill(isUnfinishedDate(filters[name]) ? "" : filters[name])} w-full ${room}`}
                {...dateField(name)}
              />
            </div>
          ))}
          <div className="contents">
            <label htmlFor={`${id}-category`} className="sr-only">
              Category
            </label>
            <select
              id={`${id}-category`}
              value={filters.categoryId}
              onChange={(event) => onChange({ categoryId: event.target.value })}
              className={`${pill(filters.categoryId)} max-sm:basis-full`}
            >
              <option value="">All categories</option>
              {categories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.label}
                </option>
              ))}
              <option value={UNCATEGORIZED_FILTER}>Uncategorized</option>
            </select>
          </div>
          <div className="contents">
            <label htmlFor={`${id}-status`} className="sr-only">
              Status
            </label>
            <select
              id={`${id}-status`}
              value={filters.status}
              onChange={(event) =>
                onChange({
                  status: event.target.value as TransactionFilters["status"],
                })
              }
              className={`${pill(filters.status)} max-sm:basis-full`}
            >
              <option value="">Any status</option>
              <option value="pending">Pending</option>
              <option value="posted">Posted</option>
            </select>
          </div>
        </div>

        <div className="flex min-w-0 gap-2 empty:hidden max-sm:basis-full">
          {filters.watch && (
            <button
              type="button"
              aria-label={`Leave the filter Watching ${filters.watch.name}`}
              onClick={() => onRemove({ watch: null })}
              className={`${pill(1)} inline-flex min-w-0 max-w-full max-sm:grow items-center gap-1.5 cursor-pointer`}
            >
              <span className="truncate">Watching {filters.watch.name}</span>
              <X size={16} aria-hidden className="shrink-0" />
            </button>
          )}
          {active.length > 0 ? (
            <button
              type="button"
              onClick={() => onRemove(EMPTY_TRANSACTION_FILTERS)}
              aria-label="Clear filters"
              className={`${SECONDARY_BUTTON_CLASS} ${filters.watch ? "" : "max-sm:grow"}`}
            >
              <X size={16} aria-hidden />
              Clear
            </button>
          ) : null}
        </div>
      </div>

      {dateProblem ? (
        <p
          id={dateErrorId}
          role={dateProblem === "reversed" ? "alert" : "status"}
          className="mt-3 text-sm font-medium text-error"
        >
          {dateProblem === "reversed"
            ? "The start date is after the end date."
            : "Finish the date, including the full year."}{" "}
          Results still use the previous dates.
        </p>
      ) : null}
    </form>
  );
}
