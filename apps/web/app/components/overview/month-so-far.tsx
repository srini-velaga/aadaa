"use client";

import type { components } from "@finance/api-client";
import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { amountDirection } from "../transactions/transactions.format";
import { money } from "./format";
import { unfinishedMonth } from "./period";
import { BigAmount, Tile } from "./tile";

type CashFlow = components["schemas"]["CashFlow"];
type Names = readonly { id: string; name: string }[] | null;

const monthNames = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-US", {
    month: "long",
    timeZone: "UTC",
    ...options,
  });
const [ongoing, over] = [monthNames({}), monthNames({ year: "numeric" })];

/**
 * Which accounts the activity is from, unless it is from all of them. An archived one
 * without any activity is not missed.
 */
export function activityScope(
  { coverage }: Pick<CashFlow, "coverage">,
  names: Names,
) {
  const { included, unavailable, unsupported } = coverage;
  const missing = new Set([...unavailable, ...unsupported]);
  const active = new Set(names?.map(({ id }) => id));
  const total =
    included + [...missing].filter((id) => !names || active.has(id)).length;
  if (included === total) return null;
  const [only, ...others] = names?.filter(({ id }) => !missing.has(id)) ?? [];
  return included === 1 && only && others.length === 0
    ? `${only.name} only`
    : `From ${included} of ${total} accounts`;
}

function Part({ name, amount }: { name: string; amount: string }) {
  return (
    <div className="flex flex-wrap gap-x-2">
      <dt className="text-muted">{name}</dt>
      <dd className="font-bold">{amount}</dd>
    </div>
  );
}

/** The latest month with transactions, by the same rules as Cash flow on Trends. */
export function MonthSoFar({
  report,
  names,
}: {
  report: CashFlow;
  /** The active accounts. Null when they are not known. */
  names: Names;
}) {
  const month = report.months.at(-1);
  if (!month || month.spending === null) return null;
  const { period, spending, income, net } = month;
  const open = unfinishedMonth(report) === period;
  const day = new Date(period + "-01");
  const less = net !== null && amountDirection(net) === "out";
  return (
    <Tile
      name={open ? `${ongoing.format(day)} so far` : over.format(day)}
      note={activityScope(report, names)}
    >
      <p className="mt-2">
        <BigAmount amount={spending} className="text-[2rem]" />
        <span className="block text-sm leading-6 text-muted">
          Spent{open && " this month"}
        </span>
      </p>
      <dl className="mt-3 flex flex-wrap justify-between gap-x-6 gap-y-1 tabular-nums">
        <Part name="Income" amount={money(income)} />
        <Part
          name={less ? "Overspent" : "Kept"}
          amount={money(net && less ? net.replace(/^-/, "") : net)}
        />
      </dl>
      <Link
        prefetch={false}
        href="/trends#cash-flow"
        className="mt-2 -mb-2 inline-flex min-h-11 items-center gap-1 self-start rounded-lg text-sm font-semibold text-action underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        See cash flow
        <ChevronRight size={16} aria-hidden />
      </Link>
    </Tile>
  );
}
