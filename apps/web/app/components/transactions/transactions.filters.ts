import type {
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionFilters,
  TransactionRecord,
} from "./transactions.types";
import { accountName, formatTransactionDate } from "./transactions.format";

export const UNCATEGORIZED_FILTER = "uncategorized";

export const EMPTY_TRANSACTION_FILTERS: TransactionFilters = {
  search: "",
  accountId: "",
  dateFrom: "",
  dateTo: "",
  status: "",
  categoryId: "",
};

export function effectiveCategory(
  transaction: TransactionRecord,
): string | null {
  return (
    transaction.categoryOverride ??
    transaction.ruleCategory ??
    startingCategory(transaction)
  );
}

/** What it has without a choice or a rule of the owner's. */
export function startingCategory({
  providerCategory,
  automaticCategory,
}: TransactionRecord): string | null {
  return providerCategory ?? automaticCategory ?? null;
}

/** Whether the category in effect is our own label. */
export function isAutomatic(transaction: TransactionRecord): boolean {
  return Boolean(
    transaction.automaticCategory &&
    !transaction.categoryOverride &&
    !transaction.ruleCategory,
  );
}

export function matchesCategoryFilter(
  transaction: TransactionRecord,
  categoryId: string,
): boolean {
  if (!categoryId) return true;
  const category = effectiveCategory(transaction);
  return categoryId === UNCATEGORIZED_FILTER
    ? category === null
    : category === categoryId;
}

/** Stands in for a date field with parts missing, which a browser reports as empty. */
export const UNFINISHED_DATE = "0000";

/**
 * Browsers also report years such as 0002 and 0202 while 2026 is being typed,
 * so an early year means the date is unfinished. ISO calendar dates sort as text.
 */
export function isUnfinishedDate(date: string): boolean {
  return date !== "" && date < "1900";
}

export type DateProblem = "unfinished" | "reversed";

export function findDateProblem({
  dateFrom,
  dateTo,
}: TransactionFilters): DateProblem | null {
  if (isUnfinishedDate(dateFrom) || isUnfinishedDate(dateTo)) {
    return "unfinished";
  }
  return dateFrom && dateTo && dateFrom > dateTo ? "reversed" : null;
}

/** Turns form values into a usable query. Unusable dates keep the applied ones. */
export function resolveFilters(
  draft: TransactionFilters,
  applied: TransactionFilters,
): TransactionFilters {
  const dates = findDateProblem(draft) ? applied : draft;
  return {
    ...draft,
    search: draft.search.trim(),
    dateFrom: dates.dateFrom,
    dateTo: dates.dateTo,
  };
}

export function sameFilters(
  a: TransactionFilters,
  b: TransactionFilters,
): boolean {
  return (Object.keys(a) as (keyof TransactionFilters)[]).every(
    (key) => a[key] === b[key],
  );
}

export interface ActiveFilter {
  /** Visible name of the filter. */
  name: string;
  value: string;
  /** Values that switch this filter off. */
  cleared: Partial<TransactionFilters>;
  /** Folded behind "More filters" on small screens. */
  folded: boolean;
}

export function describeActiveFilters(
  filters: TransactionFilters,
  accounts: readonly TransactionAccountOption[] | null,
  categories: readonly TransactionCategoryOption[],
): ActiveFilter[] {
  const active: ActiveFilter[] = [];
  const search = filters.search.trim();
  if (search) {
    active.push({
      name: "search",
      value: `“${search}”`,
      cleared: { search: "" },
      folded: false,
    });
  }
  if (filters.accountId) {
    active.push({
      name: "account",
      value: accountName(filters.accountId, accounts),
      cleared: { accountId: "" },
      folded: false,
    });
  }
  if (filters.dateFrom || filters.dateTo) {
    const from = filters.dateFrom && formatTransactionDate(filters.dateFrom);
    const to = filters.dateTo && formatTransactionDate(filters.dateTo);
    active.push({
      name: "dates",
      value:
        from && to ? `${from} to ${to}` : from ? `from ${from}` : `to ${to}`,
      cleared: { dateFrom: "", dateTo: "" },
      folded: true,
    });
  }
  if (filters.status) {
    active.push({
      name: "status",
      value: filters.status === "pending" ? "Pending" : "Posted",
      cleared: { status: "" },
      folded: true,
    });
  }
  if (filters.categoryId) {
    active.push({
      name: "category",
      value:
        filters.categoryId === UNCATEGORIZED_FILTER
          ? "Uncategorized"
          : (categories.find((category) => category.id === filters.categoryId)
              ?.label ?? "Unknown category"),
      cleared: { categoryId: "" },
      folded: true,
    });
  }
  return active;
}
