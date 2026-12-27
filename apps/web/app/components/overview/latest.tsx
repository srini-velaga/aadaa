import { CategoryIcon } from "../category";
import { useCategories } from "../category-list";
import {
  displayRows,
  transactionSign,
  rowCategory,
  TransactionAmount,
  TransactionSign,
  type DisplayRow,
} from "../transactions/transaction-sign";
import type { AccountNames } from "./coverage";
import {
  effectiveCategory,
  formatTransactionDate as date,
  unsavedTransactions,
} from "../transactions/transactions.format";
import type { TransactionPage } from "../transactions/transactions.types";
import { Tile } from "./tile";

function Row({
  transaction,
  other,
  accounts,
}: DisplayRow & { accounts: AccountNames }) {
  const { merchant } = transaction;
  const categories = useCategories();
  const sign = transactionSign(transaction, accounts, categories, other);
  const label = rowCategory(transaction, categories, sign);
  const id = effectiveCategory(transaction);
  return (
    <li className="flex min-h-15 items-center gap-3 py-1.5 lg:min-h-18">
      <CategoryIcon category={id} categories={categories} />
      <span className="flex min-w-0 grow flex-wrap items-center justify-between gap-x-3">
        <span className="min-w-0 grow basis-32 [overflow-wrap:anywhere]">
          <span
            className={
              sign ? "block font-semibold text-muted" : "block font-semibold"
            }
          >
            {merchant ?? "Unknown merchant"}
          </span>
          <span className="block text-sm text-muted">
            <time dateTime={transaction.date}>{date(transaction.date)}</time>
            {label && ` · ${label}`}
            {sign && <TransactionSign sign={sign} />}
          </span>
        </span>
        <span
          className={`ml-auto tabular-nums ${sign ? "font-normal text-muted" : "font-semibold"}`}
        >
          <TransactionAmount transaction={transaction} moved={!!other} />
        </span>
      </span>
    </li>
  );
}

export function Latest({
  page,
  accounts = null,
}: {
  page: TransactionPage;
  accounts?: AccountNames;
}) {
  const unsaved = page.coverageGaps.reduce((sum, { count }) => sum + count, 0);
  return (
    <Tile
      name="Latest"
      note="Newest posted transactions"
      link={{ href: "/transactions", label: "All transactions" }}
    >
      {page.items.length > 0 ? (
        <ul aria-label="Latest transactions" className="mt-3">
          {displayRows(page.items).map(({ transaction, other }) => (
            <Row
              key={transaction.id}
              transaction={transaction}
              other={other}
              accounts={accounts}
            />
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-sm leading-6 text-muted">
          No transactions have posted yet.
        </p>
      )}
      {unsaved > 0 && (
        <p className="mt-auto pt-4 text-sm text-warning">
          Some may be missing: {unsavedTransactions(unsaved)}.
        </p>
      )}
    </Tile>
  );
}
