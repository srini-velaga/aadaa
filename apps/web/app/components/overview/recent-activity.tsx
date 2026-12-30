"use client";

import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { CategoryIcon } from "../category";
import { useCategories } from "../category-list";
import {
  displayRows,
  rowCategory,
  TransactionAmount,
  transactionSign,
} from "../transactions/transaction-sign";
import {
  amountDirection,
  effectiveCategory,
} from "../transactions/transactions.format";
import type {
  TransactionAccountOption,
  TransactionRecord,
} from "../transactions/transactions.types";
import { dayName } from "./format";
import { RowContent, rowsClass, Tile } from "./tile";

const SHOWN = 3;

/** The latest few transactions. Everything about them is on their own page. */
export function RecentActivity({
  items,
  accounts,
  scope,
}: {
  items: readonly TransactionRecord[];
  accounts: readonly TransactionAccountOption[] | null;
  /** Which accounts they are from, unless that is all of them. */
  scope: string | null;
}) {
  const categories = useCategories();
  const rows = displayRows(items).slice(0, SHOWN);
  if (rows.length === 0) return null;
  return (
    <Tile name="Recent activity" note={scope}>
      <ul
        aria-label="Recent activity"
        className={"mt-2 divide-y divide-ink/10 " + rowsClass}
      >
        {rows.map(({ transaction, other }) => {
          const sign = transactionSign(
            transaction,
            accounts,
            categories,
            other,
          );
          const about = [
            dayName(transaction.date),
            rowCategory(transaction, categories, sign) || sign?.label,
            transaction.status === "pending" && "Pending",
          ].filter((text, index, all) => text && all.indexOf(text) === index);
          const income = amountDirection(transaction.amount) === "in";
          return (
            <li key={transaction.id} className="flex items-center gap-3 py-3">
              <RowContent
                icon={
                  <CategoryIcon
                    category={effectiveCategory(transaction)}
                    categories={categories}
                  />
                }
                name={transaction.merchant}
                about={about.join(" · ")}
                amount={
                  <TransactionAmount
                    transaction={transaction}
                    moved={!!other}
                  />
                }
                tone={income && !other ? "text-action" : ""}
              />
            </li>
          );
        })}
      </ul>
      <Link
        prefetch={false}
        href="/transactions"
        className="mt-1 -mb-2 inline-flex min-h-11 items-center gap-1 self-start rounded-lg text-sm font-semibold text-action underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        All transactions
        <ChevronRight size={16} aria-hidden />
      </Link>
    </Tile>
  );
}
