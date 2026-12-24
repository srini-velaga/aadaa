"use client";

import { useId, useState } from "react";
import { ChevronDown, ChevronUp, X } from "lucide-react";
import {
  UNCATEGORIZED_FILTER,
  UNFINISHED_DATE,
  describeActiveFilters,
  isUnfinishedDate,
  type DateProblem,
} from "./transactions.filters";
import {
  INPUT_CLASS,
  LABEL_CLASS,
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
  onClear: () => void;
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
}: {
  id: string;
  value: string;
  onChange: (value: string) => void;
  errorId?: string;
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
      className={INPUT_CLASS}
    />
  );
}

/**
 * Search and account stay visible on small screens. Dates, status and category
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
  onClear,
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

  return (
    <form
      role="search"
      noValidate
      aria-label="Filter transactions"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
      className="rounded-3xl border border-ink/10 bg-white p-4 sm:p-6"
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="min-w-0">
          <label htmlFor={`${id}-search`} className={LABEL_CLASS}>
            Search
          </label>
          <input
            id={`${id}-search`}
            type="search"
            autoComplete="off"
            placeholder="Merchant name"
            maxLength={100}
            value={filters.search}
            onChange={(event) => onChange({ search: event.target.value })}
            className={INPUT_CLASS}
          />
        </div>
        <div className="min-w-0">
          <label htmlFor={`${id}-account`} className={LABEL_CLASS}>
            Account
          </label>
          <select
            id={`${id}-account`}
            disabled={accounts === null}
            value={filters.accountId}
            onChange={(event) => onChange({ accountId: event.target.value })}
            className={INPUT_CLASS}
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
        </div>
      </div>

      <button
        type="button"
        aria-expanded={open}
        aria-controls={`${id}-more`}
        onClick={() => setOpen((previous) => !previous)}
        className={`${SECONDARY_BUTTON_CLASS} mt-4 w-full sm:hidden`}
      >
        {foldedCount > 0
          ? `More filters (${foldedCount} active)`
          : "More filters"}
        {open ? (
          <ChevronUp size={16} aria-hidden />
        ) : (
          <ChevronDown size={16} aria-hidden />
        )}
      </button>

      <div
        id={`${id}-more`}
        className={`${open ? "grid" : "hidden"} mt-4 grid-cols-1 gap-4 sm:grid sm:grid-cols-2 lg:grid-cols-4`}
      >
        <div className="min-w-0">
          <label htmlFor={`${id}-from`} className={LABEL_CLASS}>
            From
          </label>
          <DateInput
            key={dateFieldsKey}
            id={`${id}-from`}
            {...dateField("dateFrom")}
          />
        </div>
        <div className="min-w-0">
          <label htmlFor={`${id}-to`} className={LABEL_CLASS}>
            To
          </label>
          <DateInput
            key={dateFieldsKey}
            id={`${id}-to`}
            {...dateField("dateTo")}
          />
        </div>
        <div className="min-w-0">
          <label htmlFor={`${id}-status`} className={LABEL_CLASS}>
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
            className={INPUT_CLASS}
          >
            <option value="">Pending and posted</option>
            <option value="pending">Pending</option>
            <option value="posted">Posted</option>
          </select>
        </div>
        <div className="min-w-0">
          <label htmlFor={`${id}-category`} className={LABEL_CLASS}>
            Category
          </label>
          <select
            id={`${id}-category`}
            value={filters.categoryId}
            onChange={(event) => onChange({ categoryId: event.target.value })}
            className={INPUT_CLASS}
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

      {active.length > 0 ? (
        <button
          type="button"
          onClick={onClear}
          className={`${SECONDARY_BUTTON_CLASS} mt-4`}
        >
          <X size={16} aria-hidden />
          Clear filters
        </button>
      ) : null}
    </form>
  );
}
