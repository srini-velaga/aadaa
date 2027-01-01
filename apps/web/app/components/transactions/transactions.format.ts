import { formatExactAmount } from "../charts/charts-format";
import {
  isValidIsoDate,
  isValidDecimalString,
  isZeroDecimalString,
} from "../manual-accounts/manual-accounts.validation";
import type {
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionRecord,
} from "./transactions.types";

export type AmountDirection = "in" | "out" | "none";

/** Reads direction from the text of the amount. Null when it is not a decimal string. */
export function amountDirection(amount: string): AmountDirection | null {
  if (!isValidDecimalString(amount)) return null;
  if (isZeroDecimalString(amount)) return "none";
  return amount.startsWith("-") ? "out" : "in";
}

/**
 * Shows direction and the currency's symbol, without rounding. A currency that
 * cannot be styled keeps its code at the end. Null when unreadable.
 */
export function formatTransactionAmount(
  amount: string,
  currency: string,
): string | null {
  const direction = amountDirection(amount);
  if (direction === null) return null;
  const unsigned = amount.replace(/^-/, "");
  const styled = formatExactAmount(unsigned, currency, "en-US");
  const sign = direction === "in" ? "+" : direction === "out" ? "-" : "";
  if (styled) return `${sign}${styled}`;
  const [whole, fraction] = unsigned.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}${fraction ? "." + fraction : ""} ${currency.trim()}`.trimEnd();
}

export function formatTransactionDate(isoDate: string): string {
  if (!isValidIsoDate(isoDate)) return isoDate;
  return new Intl.DateTimeFormat("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(new Date(isoDate + "T00:00:00Z"));
}

const kept = new Set(["ACH", "ATM", "IRS", "LLC", "UPS", "USA", "USPS"]);
/** What a bank adds after the name: a store or reference number, or "POS". */
const reference = /^(?:#?\d{3,}|POS)$/;

function isRaw(text: string): boolean {
  return text.includes("_") || (/\p{Lu}/u.test(text) && !/\p{Ll}/u.test(text));
}

/** Only a text in capitals or with underscores is a bank's own. Others stay as they are. */
function readable(text: string): string {
  if (!isRaw(text)) return text;
  const words = text.split(/[_\s]+/).filter(Boolean);
  // A check is told apart by its number.
  if (!/^(?:CHECK|CHK)$/i.test(words[0] ?? ""))
    while (words.length > 1 && reference.test(words[words.length - 1]))
      words.pop();
  // A short name on its own is as likely one that is written so, such as IKEA.
  if (words.length === 1 && words[0].length < 5) return words[0];
  return (
    words
      .map((word) =>
        // Without a vowel it is likely an abbreviation, such as CVS.
        kept.has(word) ||
        !/[AEIOUY]/.test(word.normalize("NFD")) ||
        /[\p{Ll}\d]/u.test(word)
          ? word
          : word
              .toLowerCase()
              .replace(/\p{L}/u, (letter) => letter.toUpperCase()),
      )
      .join(" ") || text
  );
}

/**
 * The name of a transaction on the page. The details keep the bank's own text. A transfer
 * without a readable name is called after the account on the other side, if that is known.
 */
export function transactionName(
  { merchant, exclusion }: Pick<TransactionRecord, "merchant" | "exclusion">,
  /** Such as "To Savings", or "Own transfer" where the other account is not known. */
  sign?: { label: string; namesAccount?: boolean } | null,
): string {
  const moved =
    exclusion?.kind === "internal_transfer" ||
    exclusion?.kind === "card_payment";
  if (moved && sign && (!merchant || (sign.namesAccount && isRaw(merchant))))
    return sign.label;
  return merchant ? readable(merchant) : "Unknown merchant";
}

export function countTransactions(count: number): string {
  return `${count.toLocaleString("en-US")} ${count === 1 ? "transaction" : "transactions"}`;
}

export function unsavedTransactions(count: number): string {
  return `${count} bank ${count === 1 ? "transaction" : "transactions"} could not be saved`;
}

export function accountName(
  accountId: string,
  accounts: readonly TransactionAccountOption[] | null,
): string {
  return (
    accounts?.find((account) => account.id === accountId)?.name ??
    (accounts === null ? "Account name unavailable" : "Unknown account")
  );
}

export function categoryLabel(
  categoryId: string | null,
  categories: readonly TransactionCategoryOption[],
): string {
  if (categoryId === null) return "Uncategorized";
  return (
    categories.find((category) => category.id === categoryId)?.label ??
    "Unknown category"
  );
}

export function isIncome({ id, own }: TransactionCategoryOption): boolean {
  return id === "income" || own === "income";
}

/** What a category does to income and spending, for more than one transaction. */
export function categoryEffect(
  categoryId: string,
  categories: readonly TransactionCategoryOption[],
): string {
  const category = categories.find(({ id }) => id === categoryId);
  if (!category) return "";
  if (isIncome(category))
    return "Money in counts as income and does not lower your spending.";
  if (category.id === "card_payment")
    return "These count as neither income nor spending. The purchases on the card count instead, so link that card too.";
  return category.spending
    ? "Money out counts as spending, and money in lowers it."
    : "These count as neither income nor spending.";
}

/** Which rule gives a transaction its category. */
export function describeRule(
  { categoryOverride, ruleCategory, ruleKeyword }: TransactionRecord,
  categories: readonly TransactionCategoryOption[],
): string {
  const label = categoryLabel(ruleCategory, categories);
  const when = ruleKeyword
    ? `when the description contains “${ruleKeyword}”`
    : "for exactly this description";
  const wins = categoryOverride ? " Your own category for this one wins." : "";
  return `${label}, ${when}.${wins}`;
}

export function isLeftOut({ exclusion }: TransactionRecord): boolean {
  return exclusion?.kind === "left_out_by_owner";
}

type Categorized = Pick<
  TransactionRecord,
  "categoryOverride" | "ruleCategory" | "providerCategory" | "automaticCategory"
>;

/** What it has without a choice or a rule of the owner's. */
export function startingCategory({
  providerCategory,
  automaticCategory,
}: Categorized): string | null {
  return providerCategory ?? automaticCategory ?? null;
}

/** Whether the category in effect is our own label. */
export function isAutomatic(transaction: Categorized): boolean {
  return Boolean(
    transaction.automaticCategory &&
    !transaction.categoryOverride &&
    !transaction.ruleCategory,
  );
}

export function effectiveCategory(transaction: Categorized) {
  return (
    transaction.categoryOverride ??
    transaction.ruleCategory ??
    startingCategory(transaction)
  );
}

export function totalName(
  transaction: Categorized & { amount: string },
  categories: readonly TransactionCategoryOption[],
) {
  const id = effectiveCategory(transaction);
  const category = categories.find((option) => option.id === id);
  if (category && isIncome(category)) return "income";
  if (category?.spending) return "spending";
  return amountDirection(transaction.amount) === "in" ? "income" : "spending";
}

/** Explains why a transaction is left out of income and spending. Empty when it counts. */
export function describeExclusion(
  transaction: TransactionRecord,
  accounts: readonly TransactionAccountOption[] | null,
  categories: readonly TransactionCategoryOption[],
): string {
  const { exclusion } = transaction;
  if (!exclusion) return "";
  const counterpart = accounts?.find(
    (account) => account.id === exclusion.counterpartAccountId,
  )?.name;
  const direction = { in: "from", out: "to", none: "with" }[
    amountDirection(transaction.amount) ?? "none"
  ];

  if (exclusion.kind === "pending")
    return "This transaction does not count until it posts.";
  if (exclusion.kind === "unsupported_currency")
    return "This transaction does not count because its currency is not supported.";
  if (exclusion.kind === "left_out_by_owner")
    return `You chose not to count this transaction in ${totalName(transaction, categories)}.`;
  if (exclusion.kind === "not_counted_category") {
    const id = effectiveCategory(transaction);
    return categories.some((category) => category.id === id && category.own)
      ? `You chose that ${categoryLabel(id, categories)} does not count.`
      : "Money in this category is kept apart from income and spending.";
  }
  if (exclusion.kind === "uncategorized")
    return isAutomatic(transaction)
      ? "This transaction does not count until you say whether it is a transfer."
      : "This transaction does not count until it has a category.";
  if (exclusion.kind === "card_payment") {
    if (!exclusion.counterpartAccountId)
      return "This card payment does not count because no matching transaction is known.";
    return `The purchases on the card are already counted, so counting this payment${counterpart ? ` ${direction} ${counterpart}` : ""} would double them.`;
  }
  return `Moved between your own accounts${
    counterpart ? ` (${direction} ${counterpart})` : ""
  }, so it is not income or spending.`;
}

/** Before the first transaction. A search that finds nothing says something else. */
export const NO_ACTIVITY = {
  title: "No transactions yet",
  text: "New payments and deposits will appear here.",
} as const;
