import { CircleMinus, Clock, Coins, ArrowRightLeft, Tag } from "lucide-react";
import {
  amountDirection,
  categoryLabel,
  effectiveCategory,
  formatTransactionAmount,
  isAutomatic,
  totalName,
} from "./transactions.format";
import type {
  TransactionRecord,
  TransactionCategoryOption,
  TransactionAccountOption,
} from "./transactions.types";

type Accounts = readonly TransactionAccountOption[] | null;
type Categories = readonly TransactionCategoryOption[];

function matched(transaction: TransactionRecord) {
  const kind = transaction.exclusion?.kind;
  if (
    transaction.status !== "posted" ||
    (kind !== "internal_transfer" && kind !== "card_payment")
  )
    return;
  return transaction.transfers?.find((pair) => pair.state === "matched");
}

export interface DisplayRow {
  transaction: TransactionRecord;
  other?: TransactionRecord;
}

/** Group only reciprocal matches, without changing the records or page boundaries. */
export function displayRows(items: readonly TransactionRecord[]) {
  const loaded = new Map(items.map((item) => [item.id, item]));
  const hidden = new Set<string>();
  const rows: DisplayRow[] = [];
  for (const transaction of items) {
    if (hidden.has(transaction.id)) continue;
    const row: DisplayRow = { transaction };
    rows.push(row);
    const other = otherSide(transaction, loaded);
    if (other) {
      row.other = other;
      hidden.add(other.id);
    }
  }
  return rows;
}

/** The digits that count, because one bank can write 300.0 and another 300.00. */
function size(amount: string) {
  return amount
    .replace(/^-/, "")
    .replace(/(\.\d*?)0+$/, "$1")
    .replace(/\.$/, "");
}

export function otherSide(
  transaction: TransactionRecord,
  loaded: ReadonlyMap<string, TransactionRecord>,
) {
  if (!loaded.has(transaction.id)) return;
  const pair = matched(transaction);
  if (!pair) return;
  const other = loaded.get(pair.other.id);
  if (!other || other.currency !== transaction.currency) return;
  const back = matched(other);
  if (
    !back ||
    back.other.id !== transaction.id ||
    back.outflowId !== pair.outflowId ||
    back.inflowId !== pair.inflowId
  )
    return;
  const [out, incoming] =
    transaction.id === pair.outflowId
      ? [transaction, other]
      : [other, transaction];
  if (
    out.id === pair.outflowId &&
    incoming.id === pair.inflowId &&
    amountDirection(out.amount) === "out" &&
    amountDirection(incoming.amount) === "in" &&
    size(out.amount) === size(incoming.amount)
  )
    return other;
}

type SignInput = Pick<
  TransactionRecord,
  | "amount"
  | "exclusion"
  | "providerCategory"
  | "ruleCategory"
  | "categoryOverride"
  | "automaticCategory"
> & { accountId?: string };

export function transactionSign(
  transaction: SignInput,
  accounts: Accounts,
  categories: Categories,
  other?: Pick<TransactionRecord, "accountId">,
) {
  const { exclusion, amount } = transaction;
  if (!exclusion) return null;
  switch (exclusion.kind) {
    case "pending":
      return { Icon: Clock, label: "Pending" };
    case "unsupported_currency":
      return { Icon: Coins, label: "Other currency" };
    case "uncategorized":
      // Our own label is no answer to whether it is a transfer.
      return isAutomatic(transaction)
        ? { Icon: ArrowRightLeft, label: "Possible transfer" }
        : { Icon: Tag, label: "No category" };
    case "not_counted_category":
      return {
        Icon: CircleMinus,
        label: `Not in ${totalName(transaction, categories)}`,
      };
    case "left_out_by_owner":
      return {
        Icon: CircleMinus,
        label: `Not in ${totalName(transaction, categories)}, your choice`,
      };
    case "internal_transfer":
    case "card_payment": {
      const name = accounts?.find(
        (a) => a.id === (other?.accountId ?? exclusion.counterpartAccountId),
      )?.name;
      const own = accounts?.find((a) => a.id === transaction.accountId)?.name;
      const direction = amountDirection(amount);
      let named: string | undefined;
      if (other && own && name)
        named = direction === "out" ? `${own} to ${name}` : `${name} to ${own}`;
      else if (!other && name && (direction === "in" || direction === "out"))
        named = direction === "in" ? `From ${name}` : `To ${name}`;
      return {
        Icon: ArrowRightLeft,
        label:
          named ??
          (exclusion.kind === "card_payment" ? "Card payment" : "Own transfer"),
        namesAccount: named !== undefined,
      };
    }
  }
}

type Sign = NonNullable<ReturnType<typeof transactionSign>>;

export function TransactionSign({ sign: { Icon, label } }: { sign: Sign }) {
  return (
    <span className="flex items-start gap-1 text-sm leading-5 text-muted">
      <Icon size={14} aria-hidden className="mt-0.5 shrink-0" />
      {label}
    </span>
  );
}

export function rowCategory(
  transaction: TransactionRecord,
  categories: Categories,
  sign: Sign | null,
) {
  const label = categoryLabel(effectiveCategory(transaction), categories);
  return sign &&
    ((transaction.exclusion?.kind === "uncategorized" &&
      effectiveCategory(transaction) === null) ||
      label === transaction.merchant ||
      label === sign.label)
    ? ""
    : label;
}

export function TransactionAmount({
  transaction,
  moved = false,
}: {
  transaction: Pick<TransactionRecord, "amount" | "currency">;
  moved?: boolean;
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
          {moved ? "Moved " : direction === "in" ? "Money in " : "Money out "}
        </span>
      )}
      {moved ? formatted.replace(/^[+-]/, "") : formatted}
    </>
  );
}
