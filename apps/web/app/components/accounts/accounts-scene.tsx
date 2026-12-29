"use client";

import { useMemo } from "react";
import { FieldScene } from "../fields/field-scene";
import { drawFields } from "../fields/fields";
import { toPlotNumber } from "../charts/charts-format";
import { money } from "../overview/format";
import {
  amountDirection,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import {
  type AccountGroup,
  accountTotals,
  type TotalsAccount,
  type TotalsReport,
} from "./totals";

const COLORS = {
  investments: "green",
  other: "yellow",
  cash: "ivory",
} as const;
const plain = new Intl.ListFormat("en-US");

/** One by its name, and more by their number. */
function named(accounts: readonly TotalsAccount[], many = "accounts") {
  return accounts.length === 1
    ? accounts[0].name
    : `${accounts.length} ${many}`;
}

function dates(accounts: readonly TotalsAccount[]) {
  const days = accounts.map(({ balance }) => balance!.as_of).sort();
  const [first, last] = [days[0], days[days.length - 1]];
  return first === last
    ? `as of ${date(first)}`
    : `with balances from ${date(first)} to ${date(last)}`;
}

function assetsNote(
  report: TotalsReport,
  sides: ReturnType<typeof accountTotals>["sides"],
) {
  if (report.assets === null)
    return "No USD balance is known yet for what you have";
  if (!sides)
    return "The parts are left out, because the accounts and the totals do not match";
  if (sides.assets.length === 0) return "No open account that holds money yet";
  const count = sides.assets.length;
  return `in ${count} ${count === 1 ? "account" : "accounts"}, ${dates(sides.assets)}`;
}

/** What is owed, as a bar as long as it would be in the fields above. */
function Debts({
  owed,
  accounts,
  scale,
}: {
  owed: string | null;
  /** Null when it is not known which accounts it covers. */
  accounts: readonly TotalsAccount[] | null;
  /** What the whole width stands for, or 0 without fields. */
  scale: number;
}) {
  const direction = owed === null ? "none" : amountDirection(owed);
  const part =
    direction === "in" && scale > 0 ? toPlotNumber(owed)! / scale : 0;
  return (
    <div className="bg-night pb-4 text-paper sm:pb-5">
      <div className="h-5.5 sm:h-7">
        {part > 0 && (
          <div
            aria-hidden="true"
            data-part="debts"
            className="h-full min-w-1 rounded-br-md bg-on-ink-spending forced-colors:bg-[CanvasText]"
            style={{ width: `${Math.min(part, 1) * 100}%` }}
          />
        )}
      </div>
      <p className="flex flex-wrap items-baseline gap-x-3 px-5 pt-2 sm:px-8">
        <span className="text-xl font-extrabold tracking-tight sm:text-2xl">
          {owed === null
            ? "What you owe is unavailable"
            : direction === "out"
              ? `${money(owed.replace(/^-/, ""))} credit in your favor`
              : `You owe ${money(owed)}`}
        </span>{" "}
        {accounts && accounts.length > 0 && (
          <span className="text-sm text-on-ink-muted sm:text-base">
            {named(accounts, "cards and loans")}
            {part > 1
              ? ". It is more than what you have, so the bar is cut off"
              : part > 0 && ", drawn on the same scale"}
          </span>
        )}
      </p>
    </div>
  );
}

function fieldsOf(
  groups: readonly AccountGroup<TotalsAccount>[],
  counted: ReadonlySet<TotalsAccount>,
) {
  const sums = new Map(groups.map((group) => [group.id, group]));
  return drawFields(
    // Cash is last, as on Investments.
    (["investments", "other", "cash"] as const).flatMap((id) => {
      const group = sums.get(id);
      if (!group) return [];
      const mine = group.accounts.filter((account) => counted.has(account));
      return {
        id,
        name: group.name,
        amount: group.sum,
        color: COLORS[id],
        note: (share: string) => `${share} of what you have, in ${named(mine)}`,
      };
    }),
  );
}

/** What the owner has as fields, and what they owe below on the same scale. */
export function AccountsScene({
  accounts,
  report,
}: {
  accounts: readonly TotalsAccount[];
  report: TotalsReport;
}) {
  const { sides, fields, below, scale, owes } = useMemo(() => {
    const { groups, sides: found } = accountTotals(accounts, report);
    const debts = groups.find(({ id }) => id === "debts");
    return {
      sides: found,
      ...fieldsOf(groups, new Set(found?.assets)),
      owes: debts?.accounts.some(({ archived_at }) => archived_at === null),
    };
  }, [accounts, report]);
  return (
    <FieldScene
      size="low"
      title="What you have"
      amount={report.assets}
      currency="USD"
      note={
        assetsNote(report, sides) +
        (below.length > 0
          ? `. ${plain.format(below)} ${below.length === 1 ? "is" : "are"} below zero and not drawn`
          : "")
      }
      fields={fields}
      label="Parts of what you have"
      band={
        owes && (
          <Debts
            owed={report.debts}
            accounts={sides && sides.debts}
            scale={scale}
          />
        )
      }
    />
  );
}
