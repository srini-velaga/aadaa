"use client";

import type { components } from "@finance/api-client";
import { ListFilter } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { categories } from "../../(shell)/transactions/filters";
import {
  addAmounts,
  rankByAmount,
  toPlotNumber,
} from "../charts/charts-format";
import { categoryColor, CategoryIcon, type CategoryColor } from "../category";
import { UNCATEGORIZED_FILTER } from "../transactions/transactions.filters";
import {
  accountName,
  categoryLabel,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import {
  Coverage,
  isProblem,
  PossibleCopies,
  type AccountNames,
} from "./coverage";
import { money } from "./format";
import { coveredDates, transactionsLink } from "./period";
import { BigAmount, Tile } from "./tile";

type Schema = components["schemas"];
type Category = Schema["CategorySpending"];

/** With one more there is nothing to fold away. */
const NAMED = 5;

// Whole class names, because Tailwind only finds those.
const fills: Record<CategoryColor, string> = {
  housing: "bg-housing",
  transport: "bg-transport",
  groceries: "bg-groceries",
  utilities: "bg-utilities",
  dining: "bg-dining",
  other: "bg-other",
};

/** Refunds can make a category negative. Those are in the list, and not drawn. */
function Bar({ parts }: { parts: { key: string; amount: string }[] }) {
  return (
    <div aria-hidden="true" className="mt-5 flex h-7 gap-0.5">
      {parts.map(({ key, amount }) => {
        const size = toPlotNumber(amount) ?? 0;
        return size > 0 ? (
          <span
            key={key}
            data-part={key}
            className={`min-w-1 basis-0 rounded-md forced-colors:border ${fills[categoryColor(key)]}`}
            style={{ flexGrow: size }}
          />
        ) : null;
      })}
    </div>
  );
}

function Entry({
  icon,
  name,
  amount,
}: {
  icon: ReactNode;
  name: string;
  amount: string;
}) {
  return (
    <>
      {icon}
      <span className="flex min-w-0 grow flex-wrap items-baseline justify-between gap-x-3 text-left sm:block">
        <span className="block text-sm text-muted">{name}</span>
        <span className="block font-semibold tabular-nums">{amount}</span>
      </span>
    </>
  );
}

const entryClass = "flex min-h-13 w-full items-center gap-3 rounded-xl";
const pressable =
  " hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

/** The bar and its list, the largest first. */
export function Categories({
  items: unsorted,
  href,
  wide = false,
}: {
  items: Category[];
  /** Six beside each other on desktop. */
  wide?: boolean;
  /** Left out where people sign in, because an address would keep the filter. */
  href?: (category: string) => string;
}) {
  const [open, setOpen] = useState(false);
  const items = rankByAmount(unsorted);
  const named = items.length > NAMED + 1 ? items.slice(0, NAMED) : items;
  const rest = items.slice(named.length);
  const more = addAmounts(rest.map(({ amount }) => amount));
  function entry({ category, amount }: Category) {
    const id = category ?? UNCATEGORIZED_FILTER;
    const content = (
      <Entry
        icon={<CategoryIcon category={category} />}
        name={categoryLabel(category, categories)}
        amount={money(amount)}
      />
    );
    return (
      <li key={id}>
        {href ? (
          <Link href={href(id)} className={entryClass + pressable}>
            {content}
          </Link>
        ) : (
          <div className={entryClass}>{content}</div>
        )}
      </li>
    );
  }
  return (
    <>
      <Bar
        parts={[
          ...named.map(({ category, amount }) => ({
            key: category ?? UNCATEGORIZED_FILTER,
            amount,
          })),
          { key: "more", amount: more },
        ]}
      />
      <ul
        aria-label="Spending by category"
        className={`mt-4 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-3 sm:gap-y-4 ${wide ? "lg:grid-cols-6" : ""}`}
      >
        {named.map(entry)}
        {rest.length > 0 && (
          <li>
            <button
              type="button"
              aria-expanded={open}
              onClick={() => setOpen(!open)}
              className={entryClass + pressable}
            >
              <Entry
                icon={
                  <span
                    aria-hidden="true"
                    className="grid size-10 shrink-0 place-items-center rounded-xl bg-other-tint text-other-text"
                  >
                    <ListFilter size={20} />
                  </span>
                }
                name={`${rest.length} more`}
                amount={money(more)}
              />
            </button>
          </li>
        )}
        {open && rest.map(entry)}
      </ul>
    </>
  );
}

function Transfers({
  report,
  accounts,
}: {
  report: Schema["CashFlow"];
  accounts: AccountNames;
}) {
  function describe(row: Schema["LedgerRow"]) {
    return [
      date(row.posted_on),
      accountName(row.account_id, accounts),
      row.merchant,
      money(row.amount, row.currency),
    ]
      .filter(Boolean)
      .join(" · ");
  }
  return (
    <>
      {report.transfers_to_review.length > 0 && (
        <div className="space-y-2 rounded-xl bg-caution p-4 text-sm">
          <h3 className="font-semibold">Transfers to review</h3>
          {report.transfers_to_review.map(({ outflow, inflow }) => (
            <p key={outflow.id + inflow.id}>
              From {describe(outflow)}
              <br />
              To {describe(inflow)}
            </p>
          ))}
        </div>
      )}
      {report.excluded
        .filter((row) => row.reason === "one_sided_transfer")
        .map((row) => (
          <p key={row.id} className="text-sm text-warning">
            One-sided transfer left out · {describe(row)}
          </p>
        ))}
    </>
  );
}

/** What the owner left out, and transfers that may still change the totals. */
export function SpendingNotes({
  report,
  accounts,
}: {
  report: Schema["CashFlow"];
  accounts: AccountNames;
}) {
  const leftOut = report.warnings.find((warning) => !isProblem(warning));
  return (
    <>
      {leftOut && <p className="text-sm">{leftOut.message}</p>}
      <Transfers report={report} accounts={accounts} />
    </>
  );
}

export function Spending({
  report,
  accounts,
  signedIn = false,
}: {
  report: Schema["CashFlow"];
  accounts: AccountNames;
  signedIn?: boolean;
}) {
  if (report.coverage.total === 0) return null;
  return (
    <Tile
      name="Spending"
      note={coveredDates(report.months)}
      link={{
        href: signedIn ? "/transactions" : transactionsLink(report.months),
        label: "See transactions",
      }}
    >
      <p className="mt-4">
        <BigAmount
          amount={report.total.spending}
          className="text-4xl sm:text-5xl"
        />
      </p>
      {report.categories.length > 0 ? (
        <Categories
          items={report.categories}
          href={
            signedIn
              ? undefined
              : (category) => transactionsLink(report.months, category)
          }
        />
      ) : (
        <p className="mt-3 max-w-prose text-sm leading-6 text-muted">
          {report.total.spending === null
            ? "No spending is known for these months yet. It appears here once an account has posted transactions in USD."
            : "No spending is counted in these months."}
        </p>
      )}
      <div className="mt-auto space-y-3 pt-4">
        <PossibleCopies warnings={report.warnings} />
        <SpendingNotes report={report} accounts={accounts} />
        <Coverage report={report} accounts={accounts} />
      </div>
    </Tile>
  );
}
