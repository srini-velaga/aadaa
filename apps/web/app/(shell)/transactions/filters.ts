import type { components } from "@finance/api-client";
import { isValidIsoDate } from "../../components/manual-accounts/manual-accounts.validation";
import type {
  TransactionCategoryOption,
  TransactionFilters,
} from "../../components/transactions/transactions.types";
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
  unlinked_cards: "Unlinked cards",
  other: "Other",
} satisfies Record<components["schemas"]["Category"], string>;

export const UNLINKED_CARDS = "unlinked_cards";

const notSpending = [
  "income",
  "transfer",
  "card_payment",
  "received_from_people",
];

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** The built-in ones, which everyone has. */
export const categories = (Object.keys(labels) as (keyof typeof labels)[]).map(
  (id) => ({
    id,
    label: labels[id],
    spending: !notSpending.includes(id),
  }),
);

type OwnCategory = components["schemas"]["OwnCategoryItem"];

/** The built-in ones, then the owner's own. */
export function withOwn(
  own: readonly OwnCategory[],
): readonly TransactionCategoryOption[] {
  return [
    ...categories,
    ...own.map(({ id, name, counts_as }) => ({
      id,
      label: name,
      spending: counts_as === "spending",
      own: counts_as,
    })),
  ];
}

/** Null for anything that can't be a category. Only the API knows whose an own one is. */
export function readCategory(id: string | null) {
  return id !== null && uuid.test(id) ? id : builtIn(id);
}

/** Those that a person can give. Only the answer about a card gives that one. */
export function choosable<Option extends { id: string }>(
  options: readonly Option[],
) {
  return options.filter(({ id }) => id !== UNLINKED_CARDS);
}

function builtIn(id: string | null) {
  return categories.find((category) => category.id === id)?.id ?? null;
}

function day(value: string) {
  return value >= "1900-01-01" && isValidIsoDate(value) ? value : "";
}

function shiftDay(day: string, offset: number) {
  const date = new Date(day);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

/** From an address. Those are only for the demo, which has no own categories. */
export function readFilters(params: URLSearchParams): TransactionFilters {
  function single(name: string) {
    const values = params.getAll(name);
    return values.length === 1 ? values[0] : "";
  }
  const account = single("account_id");
  const search = single("search").trim();
  const status = single("status");
  const category = single("category");
  const start = day(single("start"));
  const end = day(single("end"));
  const reversed = start && end && start >= end;
  return {
    accountId: uuid.test(account) ? account.toLowerCase() : "",
    dateFrom: reversed ? "" : start,
    dateTo: !reversed && end > "1900-01-01" ? shiftDay(end, -1) : "",
    categoryId:
      category === UNCATEGORIZED_FILTER ? category : (builtIn(category) ?? ""),
    status: status === "pending" || status === "posted" ? status : "",
    search: search.length <= 100 && !/[\r\n]/.test(search) ? search : "",
    // Only a signed-in person has any, and theirs are never in an address.
    watch: null,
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
    category:
      filters.categoryId === UNCATEGORIZED_FILTER
        ? UNCATEGORIZED_FILTER
        : (readCategory(filters.categoryId) ?? undefined),
    watch: filters.watch?.id,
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
