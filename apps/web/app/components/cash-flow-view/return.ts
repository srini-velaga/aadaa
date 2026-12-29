import type { components } from "@finance/api-client";
import type { Target } from "./model";
import type { Source } from "./requests";

type Selection = Target & {
  interval: components["schemas"]["Interval"];
  selected: string;
  section?: "Spending" | "Cash flow";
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
