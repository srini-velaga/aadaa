import type { components } from "@finance/api-client";
import type { Target } from "./model";
import type { Source } from "./requests";

type Selection = Target & {
  interval: components["schemas"]["Interval"];
  selected: string;
  section?: "Spending" | "Cash flow";
  /** Where the full screen view was opened, which has no section. */
  from?: string;
  /** Left from This month, which leaves the choice of period as it was. */
  now?: { picked?: string };
  /** The period that it was opened for, which can be another one by now. */
  opened?: string;
};

// Only an opaque marker goes in history. Resolve the periods against fresh data
// on Back, without saving figures or category names in browser storage.
let last:
  { id: string; owner: Source["sessionId"]; selection: Selection } | undefined;

export function rememberSelection(source: Source, selection: Selection) {
  const id = crypto.randomUUID();
  last = { id, owner: source.sessionId, selection };
  history.replaceState({ ...history.state, categoryTrend: id }, "");
}

export function returningSelection(source: Source) {
  if (
    typeof window === "undefined" ||
    !last ||
    last.owner !== source.sessionId ||
    last.id !== history.state?.categoryTrend
  )
    return;
  return last.selection;
}

// The fragment identifies only the tab. The category and date stay in this tab's memory.
let pending: { owner: Source["sessionId"]; target: Target } | undefined;
export function sendToTrends(
  source: Pick<Source, "sessionId">,
  target: Target,
) {
  pending = { owner: source.sessionId, target };
}
export function arrivingAlert(source: Source) {
  if (
    typeof window === "undefined" ||
    !pending ||
    pending.owner !== source.sessionId ||
    // Trends can be drawn just before the address changes to it.
    (location.pathname === "/trends" && location.hash !== "#cash-flow")
  )
    return;
  return pending.target;
}
export function clearAlert() {
  pending = undefined;
}

/** The same for one account in Forecast. */
let account: { owner: Source["sessionId"]; id: string } | undefined;
export const FORECAST = "/trends#next-30-days";
export function sendToForecast(source: Pick<Source, "sessionId">, id: string) {
  account = { owner: source.sessionId, id };
}
export function arrivingAccount(source: Pick<Source, "sessionId">) {
  if (
    typeof window === "undefined" ||
    !account ||
    account.owner !== source.sessionId ||
    (location.pathname === "/trends" && location.hash !== "#next-30-days")
  )
    return;
  return account.id;
}
export function clearAccount() {
  account = undefined;
}
