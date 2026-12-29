import { EMPTY_TRANSACTION_FILTERS } from "./transactions.filters";
import type {
  MatchTotals,
  SettledChange,
  TransactionCoverageGap,
  TransactionFilters,
  TransactionPage,
  TransactionRecord,
} from "./transactions.types";

/** The parts of a transaction its owner can change. */
export type TransactionChange =
  | Pick<TransactionRecord, "categoryOverride">
  | TransactionRecord
  | Pick<TransactionRecord, "exclusion" | "unlinkedCard">
  | SettledChange;

interface SavedChange {
  transactionId: string;
  change: TransactionChange;
  /** The latest request that could have been answered with the old value. */
  throughRequestId: number;
}

export interface ExplorerState {
  applied: TransactionFilters;
  /** Only the response to this request may change the list. */
  requestId: number;
  phase: "loading" | "failed" | "ready";
  error: string;
  items: readonly TransactionRecord[];
  nextCursor: string | null;
  coverageGaps: readonly TransactionCoverageGap[];
  more: "idle" | "loading" | "failed";
  moreError: string;
  /** Of every match. Undefined where they are not known. */
  totals: MatchTotals | undefined;
  /** Whether the last answer had them, so that their place can be kept. */
  expectTotals: boolean;
  /** Reading the same rows and their totals again, after a change. */
  refresh: "idle" | "loading" | "failed";
  /** The newest version of every row seen, also after it leaves the list. */
  known: Readonly<Record<string, TransactionRecord>>;
  /** Oldest first, so the newest change wins. */
  savedChanges: readonly SavedChange[];
}

export type ExplorerAction =
  | { type: "queryStarted"; requestId: number; filters: TransactionFilters }
  | { type: "moreStarted"; requestId: number }
  | { type: "pageLoaded"; requestId: number; page: TransactionPage }
  | { type: "loadFailed"; requestId: number; error: string }
  /** The rows on screen stay until all of them can be replaced at once. */
  | { type: "refreshStarted"; requestId: number; more: boolean }
  | { type: "refreshed"; requestId: number; page: TransactionPage }
  | { type: "refreshFailed"; requestId: number; error: string }
  | {
      type: "changeSaved";
      transactionId: string;
      change: TransactionChange;
    };

export const initialExplorerState: ExplorerState = {
  applied: EMPTY_TRANSACTION_FILTERS,
  requestId: 0,
  phase: "loading",
  error: "",
  items: [],
  nextCursor: null,
  coverageGaps: [],
  more: "idle",
  moreError: "",
  totals: undefined,
  expectTotals: false,
  refresh: "idle",
  known: {},
  savedChanges: [],
};

export function latestVersion(
  { known }: ExplorerState,
  transaction: TransactionRecord,
): TransactionRecord {
  return known[transaction.id] ?? transaction;
}

function mergeById<T>(
  current: readonly T[],
  incoming: readonly T[],
  idOf: (value: T) => string,
): T[] {
  const merged = new Map(current.map((value) => [idOf(value), value]));
  for (const value of incoming) merged.set(idOf(value), value);
  return [...merged.values()];
}

/** Rows as they are read, with the changes that were saved in the meantime. */
function withNewerChanges(
  state: ExplorerState,
  requestId: number,
  items: readonly TransactionRecord[],
): TransactionRecord[] {
  const newer = state.savedChanges.filter(
    (saved) => requestId <= saved.throughRequestId,
  );
  return items.map((item) =>
    newer
      .filter((saved) => saved.transactionId === item.id)
      .reduce((row, { change }) => ({ ...row, ...change }), item),
  );
}

function withKnown(
  known: ExplorerState["known"],
  items: readonly TransactionRecord[],
): ExplorerState["known"] {
  return { ...known, ...Object.fromEntries(items.map((i) => [i.id, i])) };
}

export function explorerReducer(
  state: ExplorerState,
  action: ExplorerAction,
): ExplorerState {
  switch (action.type) {
    case "queryStarted":
      return {
        ...initialExplorerState,
        known: state.known,
        savedChanges: state.savedChanges,
        expectTotals: state.expectTotals,
        applied: action.filters,
        requestId: action.requestId,
      };

    case "moreStarted":
      return {
        ...state,
        requestId: action.requestId,
        more: "loading",
        moreError: "",
      };

    case "pageLoaded": {
      if (action.requestId !== state.requestId) return state;
      const incoming = withNewerChanges(
        state,
        action.requestId,
        action.page.items,
      );
      return {
        ...state,
        phase: "ready",
        items: mergeById(state.items, incoming, (item) => item.id),
        known: withKnown(state.known, incoming),
        nextCursor: action.page.nextCursor,
        // A gap that closed meanwhile can still be missing from the earlier pages.
        coverageGaps: mergeById(
          state.coverageGaps,
          action.page.coverageGaps,
          (gap) => gap.accountId ?? "",
        ),
        totals: action.page.totals,
        expectTotals: action.page.totals !== undefined,
        refresh: "idle",
        more: "idle",
        moreError: "",
      };
    }

    case "refreshStarted":
      return {
        ...state,
        requestId: action.requestId,
        refresh: "loading",
        more: action.more ? "loading" : "idle",
        moreError: "",
      };

    case "refreshed": {
      if (action.requestId !== state.requestId) return state;
      const items = withNewerChanges(
        state,
        action.requestId,
        action.page.items,
      );
      return {
        ...state,
        items,
        known: withKnown(state.known, items),
        nextCursor: action.page.nextCursor,
        coverageGaps: action.page.coverageGaps,
        totals: action.page.totals,
        refresh: "idle",
        more: "idle",
      };
    }

    case "refreshFailed":
      if (action.requestId !== state.requestId) return state;
      return {
        ...state,
        // They are from before the change.
        totals: undefined,
        refresh: "failed",
        ...(state.more === "loading"
          ? { more: "failed", moreError: action.error }
          : null),
      };

    case "loadFailed":
      if (action.requestId !== state.requestId) return state;
      return state.phase === "ready"
        ? { ...state, more: "failed", moreError: action.error }
        : { ...state, phase: "failed", error: action.error };

    case "changeSaved": {
      const { transactionId, change } = action;
      const known = state.known[transactionId];
      return {
        ...state,
        items: state.items.map((item) =>
          item.id === transactionId ? { ...item, ...change } : item,
        ),
        known: known
          ? { ...state.known, [transactionId]: { ...known, ...change } }
          : state.known,
        savedChanges: [
          ...state.savedChanges,
          { transactionId, change, throughRequestId: state.requestId },
        ],
      };
    }
  }
}
