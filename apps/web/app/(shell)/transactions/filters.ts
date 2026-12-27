import type { components } from "@finance/api-client";
import { isValidIsoDate } from "../../components/manual-accounts/manual-accounts.validation";
import type { TransactionFilters } from "../../components/transactions/transactions.types";
import { UNCATEGORIZED_FILTER } from "../../components/transactions/transactions.filters";

const labels = {
  income: "Income",
  transfer: "Transfer",
  card_payment: "Card payment",
  received_from_people: "Received from people",
  housing: "Housing",
  utilities: "Utilities",
  groceries: "Groceries",
  dining: "Dining",
  transport: "Transport",
  shopping: "Shopping",
  health: "Health",
  entertainment: "Entertainment",
  travel: "Travel",
  fees: "Fees",
  sent_to_people: "Sent to people",
  cash_and_checks: "Cash and checks",
  loan_payments: "Loan payments",
  other: "Other",
} satisfies Record<components["schemas"]["Category"], string>;

const notSpending = [
  "income",
  "transfer",
  "card_payment",
  "received_from_people",
];

export const categories = (Object.keys(labels) as (keyof typeof labels)[]).map(
  (id) => ({
    id,
    label: labels[id],
    spending: !notSpending.includes(id),
  }),
);

/** The category with this ID, or null for anything that is not one. */
export function readCategory(id: string | null) {
  return categories.find((category) => category.id === id)?.id ?? null;
}

function categoryId(
  value: string,
): keyof typeof labels | typeof UNCATEGORIZED_FILTER | undefined {
  return value === UNCATEGORIZED_FILTER
    ? value
    : categories.find((category) => category.id === value)?.id;
}

function day(value: string) {
  return value >= "1900-01-01" && isValidIsoDate(value) ? value : "";
}

function shiftDay(day: string, offset: number) {
  const date = new Date(day);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function readFilters(params: URLSearchParams): TransactionFilters {
  function single(name: string) {
    const values = params.getAll(name);
    return values.length === 1 ? values[0] : "";
  }
  const account = single("account_id");
  const search = single("search").trim();
  const status = single("status");
  const start = day(single("start"));
  const end = day(single("end"));
  const reversed = start && end && start >= end;
  return {
    accountId: uuid.test(account) ? account.toLowerCase() : "",
    dateFrom: reversed ? "" : start,
    dateTo: !reversed && end > "1900-01-01" ? shiftDay(end, -1) : "",
    categoryId: categoryId(single("category")) ?? "",
    status: status === "pending" || status === "posted" ? status : "",
    search: search.length <= 100 && !/[\r\n]/.test(search) ? search : "",
  };
}

// Links use the API's exclusive end. Only the form displays an inclusive To.
export function filterQuery(filters: TransactionFilters) {
  return {
    account_id: filters.accountId || undefined,
    start: filters.dateFrom || undefined,
    end:
      filters.dateTo && filters.dateTo < "9999-12-31"
        ? shiftDay(filters.dateTo, 1)
        : undefined,
    category: categoryId(filters.categoryId),
    status: filters.status || undefined,
    search: filters.search || undefined,
  };
}

// Only synthetic demo searches belong in links. Signed-in pages do not use this.
export function transactionUrl(filters: TransactionFilters) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filterQuery(filters))) {
    if (value) params.set(key, value);
  }
  return params.size ? `/transactions?${params}` : "/transactions";
}
