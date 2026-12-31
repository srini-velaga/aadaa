import type { components } from "@finance/api-client";
import { standing } from "../cash-flow-view/model";
import { unfinishedMonth } from "./period";

type Schema = components["schemas"];
type Recorded = Pick<Schema["CashFlow"], "months" | "as_of">;
/** What tells whether a month is known, beside its own figures. */
export type Checks = {
  loadBreakdown: (interval: "month") => Promise<Schema["Breakdown"] | null>;
  loadRecaps: () => Promise<Schema["Recaps"] | null>;
};

/** Whether what was kept in the latest month can be said, by the rule of Trends. */
export async function keptIsKnown(report: Recorded | null, checks: Checks) {
  const period = report?.months.at(-1)?.period;
  if (!report || !period) return false;
  // Only the recap knows the gaps of a finished month, and only that one has a recap.
  const open = unfinishedMonth(report) === period;
  const [breakdown, recaps] = await Promise.all([
    checks.loadBreakdown("month"),
    open ? null : checks.loadRecaps(),
  ]);
  const found = breakdown?.periods.find((each) => each.period === period);
  return !!found && (open || !!recaps) && standing(found, recaps).known;
}
