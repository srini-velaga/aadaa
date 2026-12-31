import type { components } from "@finance/api-client";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import { CategoryIcon } from "../category";
import { useCategories } from "../category-list";
import { dayLabel, spending } from "../cash-flow-view/model";
import { money } from "../overview/format";
import {
  amountDirection,
  categoryLabel,
} from "../transactions/transactions.format";

type Merchant = components["schemas"]["Merchant"];

/** Money that came back, or rows that aren't listed, are not all payments. */
function counted({ count, transactions }: Merchant) {
  const noun =
    count === transactions.length &&
    transactions.every(({ amount }) => amountDirection(amount) === "out")
      ? "payment"
      : "transaction";
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

/** Who most of a period's spending went to, the largest first. */
export function TopMerchants({ merchants }: { merchants: Merchant[] }) {
  const categories = useCategories();
  const [open, setOpen] = useState<number>();
  return (
    <ol
      aria-label="Top merchants"
      className="divide-y divide-ink/10 tabular-nums"
    >
      {merchants.map((merchant, index) => {
        const { name, amount, transactions, count } = merchant;
        const expanded = open === index;
        const Arrow = expanded ? ChevronDown : ChevronRight;
        return (
          <li key={index}>
            <button
              type="button"
              aria-expanded={expanded}
              onClick={() => setOpen(expanded ? undefined : index)}
              className="flex min-h-16 w-[calc(100%+1.25rem)] items-center gap-3 -mx-2.5 rounded-xl px-2.5 py-2.5 text-left hover:bg-page"
            >
              <CategoryIcon
                category={merchant.categories[0]}
                categories={categories}
              />
              <span className="min-w-0 grow">
                <span className="block font-semibold">{name}</span>
                <span className="block text-sm text-muted">
                  {counted(merchant)} ·{" "}
                  {merchant.categories.length > 1
                    ? `${merchant.categories.length} categories`
                    : categoryLabel(merchant.categories[0], categories)}
                </span>
              </span>
              <span className="flex items-center gap-1 text-right font-bold">
                {money(amount)}
                <Arrow size={16} aria-hidden className="shrink-0" />
              </span>
            </button>
            {expanded && (
              <ul aria-label={name + " payments"} className="pb-3 text-sm">
                {transactions.map((each) => (
                  <li
                    key={each.id}
                    className="flex justify-between gap-3 leading-7 text-muted"
                  >
                    <span>{dayLabel(each.posted_on)}</span>
                    <span className="text-right">{spending(each.amount)}</span>
                  </li>
                ))}
                {count > transactions.length && (
                  <li className="leading-7 text-muted">
                    Newest {transactions.length}
                  </li>
                )}
              </ul>
            )}
          </li>
        );
      })}
    </ol>
  );
}
