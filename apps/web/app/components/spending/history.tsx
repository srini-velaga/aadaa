import { useRef, useState } from "react";
import {
  dates,
  goesOn,
  periodName,
  size,
  type Interval,
  type Period,
} from "../cash-flow-view/model";
import { gaps } from "../cash-flow-view/statement";
import { BESIDE_SUN, Sun } from "../hills/sun";
import type { AccountNames } from "../overview/coverage";
import { money } from "../overview/format";
import { SceneAmount } from "../overview/tile";
import { amountDirection } from "../transactions/transactions.format";
import { pays, spendingOf } from "./pays";
import { sceneHead, sceneTile } from "./scene";

/** What was spent in the chosen period, which is known for these dates. */
export function PeriodSummary({
  period: p,
  asOf,
  missing,
  empty = [],
  unchecked = false,
  accounts,
}: {
  /** Left out while loading. */
  period?: Period;
  asOf: string;
  /** Accounts that a recap found a gap in. */
  missing: string[];
  /** Months in it without any transactions. */
  empty?: string[];
  /** Whether no recap could say so. */
  unchecked?: boolean;
  accounts: AccountNames;
}) {
  const known = p && spendingOf(p, accounts);
  const paying = missing.filter((id) => pays(id, accounts) !== false);
  const late = known && gaps(known, paying, [], accounts);
  const notes = [
    known && gaps(known, paying, empty, accounts),
    unchecked && p?.spending != null && "We couldn’t check it for gaps.",
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <div className="scene">
      <div className={sceneTile + " sm:min-h-56"}>
        {p && p.spending !== null && <Sun />}
        <div className={`${sceneHead} ${BESIDE_SUN} @container pb-6! sm:pb-8!`}>
          <h2 className="font-semibold sm:text-lg" aria-live="polite">
            {!p
              ? "Spending"
              : periodName(p.period) + (goesOn(p, asOf) ? " so far" : "")}
          </h2>
          {p?.spending === null ? (
            <p className="mt-3 text-lg font-semibold">No transactions</p>
          ) : (
            <SceneAmount amount={p?.spending} />
          )}
          {p && (
            <p className="figure mt-2 text-sm leading-6 sm:text-base">
              {dates(p, asOf)}
              {p.spending !== null &&
                (late || (p.partial && !goesOn(p, asOf))) &&
                " · Partial"}
            </p>
          )}
          {notes && <p className="figure mt-1 text-sm leading-6">{notes}</p>}
        </div>
      </div>
    </div>
  );
}

const names: Record<Interval, string> = {
  month: "Monthly",
  quarter: "Quarterly",
  year: "Yearly",
};
const SHOWN = 6;

/** Every period, the newest first. A row chooses the one that the rest is about. */
export function SpendingByPeriod({
  periods,
  at,
  asOf,
  interval,
  onPick,
}: {
  /** Oldest first. */
  periods: Period[];
  at: number;
  asOf: string;
  interval: Interval;
  onPick: (period: string) => void;
}) {
  const [all, showAll] = useState(false);
  const list = useRef<HTMLOListElement>(null);
  const newest = [...periods].reverse();
  const chosen = periods.length - 1 - at;
  const count = all ? newest.length : Math.max(SHOWN, chosen + 1);
  const most = Math.max(
    ...periods.map(({ spending }) =>
      spending !== null && amountDirection(spending) === "in"
        ? size(spending)
        : 0,
    ),
  );
  const name = names[interval] + " spending";
  return (
    <section
      aria-label={name}
      className="rounded-[1.75rem] bg-white p-5 tabular-nums sm:p-7"
    >
      <h2 className="text-xl font-bold tracking-tight">{name}</h2>
      <ol ref={list} className="mt-2 divide-y divide-ink/10">
        {newest.slice(0, count).map((p, index) => {
          const width =
            most && p.spending && amountDirection(p.spending) === "in"
              ? (100 * size(p.spending)) / most
              : 0;
          const state = goesOn(p, asOf)
            ? "so far"
            : p.partial && p.spending !== null
              ? "partial"
              : "";
          return (
            <li key={p.period}>
              <button
                type="button"
                aria-pressed={index === chosen}
                onClick={() => onPick(p.period)}
                className="-mx-2.5 grid min-h-15 w-[calc(100%+1.25rem)] grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 rounded-xl px-2.5 py-2.5 text-left hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 aria-pressed:bg-page forced-colors:aria-pressed:outline-2"
              >
                <span className="font-semibold">
                  {periodName(p.period)}
                  {state && (
                    <span className="font-normal text-muted"> · {state}</span>
                  )}
                </span>
                {p.spending === null ? (
                  <span className="text-right text-muted">No transactions</span>
                ) : (
                  <span className="text-right font-bold">
                    {money(p.spending)}
                  </span>
                )}
                {p.spending !== null && (
                  <span
                    aria-hidden
                    className="col-span-full h-1.5 rounded-full bg-page"
                  >
                    {width > 0 && (
                      <span
                        className="block h-full min-w-px rounded-full bg-action forced-colors:bg-[CanvasText]"
                        style={{ width: width + "%" }}
                      />
                    )}
                  </span>
                )}
              </button>
            </li>
          );
        })}
      </ol>
      {count < newest.length && (
        <button
          type="button"
          onClick={() => {
            showAll(true);
            // The button goes, so the first of the new rows takes the focus.
            requestAnimationFrame(() =>
              list.current?.querySelectorAll("button")[count]?.focus(),
            );
          }}
          className="mt-1 -ml-2.5 min-h-11 rounded-xl px-2.5 font-semibold text-action focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          Show {newest.length - count} earlier
        </button>
      )}
    </section>
  );
}
