"use client";

import type { components } from "@finance/api-client";
import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { amountDirection } from "../transactions/transactions.format";
import { money } from "./format";
import { keptIsKnown, type Checks } from "./kept";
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
  /** Accounts with transactions on screen, which are not missed. */
  seen: readonly string[] = [],
) {
  const gaps = new Set([...coverage.unavailable, ...coverage.unsupported]);
  const missing = new Set([...gaps].filter((id) => !seen.includes(id)));
  const included = coverage.included + gaps.size - missing.size;
  const active = new Set(names?.map(({ id }) => id));
  const total =
    included + [...missing].filter((id) => !names || active.has(id)).length;
  if (included === total) return null;
  const [only, ...others] = names?.filter(({ id }) => !missing.has(id)) ?? [];
  return included === 1 && only && others.length === 0
    ? `${only.name} only`
    : `From ${included} of ${total} accounts`;
}

function Part({
  name,
  amount,
  waiting = false,
}: {
  name: string;
  amount: string;
  /** Takes its place already, and says nothing yet. */
  waiting?: boolean;
}) {
  return (
    <div className={`flex flex-wrap gap-x-2 ${waiting ? "invisible" : ""}`}>
      <dt className="text-muted">{name}</dt>
      <dd className="font-bold">{amount}</dd>
    </div>
  );
}

/** The latest month with transactions, by the same rules as Cash flow on Trends. */
export function MonthSoFar({
  report,
  scope,
  checks,
  kept,
}: {
  report: CashFlow;
  checks: Checks;
  /** Where that was asked for already, and can't change. */
  kept?: Promise<boolean>;
  /** Which accounts it is from, unless that is all of them. */
  scope: string | null;
}) {
  const month = report.months.at(-1);
  const [checked, setChecked] = useState<{ period?: string; known: boolean }>();
  useEffect(() => {
    let current = true;
    const period = report.months.at(-1)?.period;
    const tell = (known: boolean) => {
      if (current) setChecked({ period, known });
    };
    // What comes with the page is not a whole promise, so nothing can be chained to it.
    (kept ?? keptIsKnown(report, checks)).then(tell, () => tell(false));
    return () => {
      current = false;
    };
  }, [report, checks, kept]);
  if (!month || month.spending === null) return null;
  const { period, spending, income, partial } = month;
  // The last answer stays until the one for a newer report arrives.
  const waiting = month.net !== null && checked?.period !== period;
  const net = waiting || checked?.known ? month.net : null;
  const open = unfinishedMonth(report) === period;
  const day = new Date(period + "-01");
  const less = net !== null && amountDirection(net) === "out";
  return (
    <Tile
      name={
        open
          ? `${ongoing.format(day)} so far`
          : over.format(day) + (partial ? " (partial)" : "")
      }
      note={scope}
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
          waiting={waiting}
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
