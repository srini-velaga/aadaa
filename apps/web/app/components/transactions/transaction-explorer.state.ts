import { EMPTY_TRANSACTION_FILTERS } from "./transactions.filters";
import type {
  TransactionCoverageGap,
  TransactionFilters,
  TransactionPage,
  TransactionRecord,
} from "./transactions.types";

/** The parts of a transaction its owner can change. */
export type TransactionChange =
  | Pick<TransactionRecord, "categoryOverride">
  | Pick<TransactionRecord, "ruleCategory">
  | Pick<TransactionRecord, "exclusion">
  | Pick<TransactionRecord, "exclusion" | "transfers">;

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
      const newer = state.savedChanges.filter(
        (saved) => action.requestId <= saved.throughRequestId,
      );
      const incoming = action.page.items.map((item) =>
        newer
          .filter((saved) => saved.transactionId === item.id)
          .reduce((row, { change }) => ({ ...row, ...change }), item),
      );
      return {
        ...state,
        phase: "ready",
        items: mergeById(state.items, incoming, (item) => item.id),
        known: {
          ...state.known,
          ...Object.fromEntries(incoming.map((item) => [item.id, item])),
        },
        nextCursor: action.page.nextCursor,
        // A gap that closed meanwhile can still be missing from the earlier pages.
        coverageGaps: mergeById(
          state.coverageGaps,
          action.page.coverageGaps,
          (gap) => gap.accountId ?? "",
        ),
        more: "idle",
        moreError: "",
      };
    }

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
