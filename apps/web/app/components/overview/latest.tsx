import { categories } from "../../(shell)/transactions/filters";
import { CategoryIcon } from "../category";
import { UNAVAILABLE } from "../charts/charts-format";
import { effectiveCategory } from "../transactions/transactions.filters";
import {
  categoryLabel,
  exclusionLabel,
  formatTransactionAmount,
  formatTransactionDate as date,
  unsavedTransactions,
} from "../transactions/transactions.format";
import type {
  TransactionPage,
  TransactionRecord,
} from "../transactions/transactions.types";
import { Tile } from "./tile";

function Row({ transaction }: { transaction: TransactionRecord }) {
  const { merchant, amount, currency, exclusion } = transaction;
  const id = effectiveCategory(transaction);
  return (
    <li className="flex min-h-15 items-center gap-3 py-1.5 lg:min-h-18">
      <CategoryIcon
        category={categories.find((category) => category.id === id)?.id ?? null}
      />
      <span className="flex min-w-0 grow flex-wrap items-center justify-between gap-x-3">
        <span className="min-w-0 grow basis-32">
          <span className="block font-semibold">
            {merchant ?? "Unknown merchant"}
          </span>
          <span className="block text-sm text-muted">
            <time dateTime={transaction.date}>{date(transaction.date)}</time>
            {" · "}
            {categoryLabel(id, categories)}
            {exclusion && ` · ${exclusionLabel(transaction)}`}
          </span>
        </span>
        <span className="ml-auto font-semibold tabular-nums">
          {formatTransactionAmount(amount, currency) ?? UNAVAILABLE}
        </span>
      </span>
    </li>
  );
}

export function Latest({ page }: { page: TransactionPage }) {
  const unsaved = page.coverageGaps.reduce((sum, { count }) => sum + count, 0);
  return (
    <Tile
      name="Latest"
      note="Newest posted transactions"
      link={{ href: "/transactions", label: "All transactions" }}
    >
      {page.items.length > 0 ? (
        <ul aria-label="Latest transactions" className="mt-3">
          {page.items.map((transaction) => (
            <Row key={transaction.id} transaction={transaction} />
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
