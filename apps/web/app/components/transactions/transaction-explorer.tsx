"use client";

import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AlertCircle } from "lucide-react";
import { TransactionDetail } from "./transaction-detail";
import {
  explorerReducer,
  initialExplorerState,
  latestVersion,
  type TransactionChange,
} from "./transaction-explorer.state";
import { TransactionFiltersForm } from "./transaction-filters";
import { TransactionAmount, TransactionResults } from "./transaction-results";
import {
  EMPTY_TRANSACTION_FILTERS,
  findDateProblem,
  matchesCategoryFilter,
  resolveFilters,
  sameFilters,
  type DateProblem,
} from "./transactions.filters";
import { formatTransactionDate, isLeftOut } from "./transactions.format";
import { ERROR_BOX_CLASS, SECONDARY_BUTTON_CLASS } from "./transactions.styles";
import type {
  CategorySaveStatus,
  DownloadTransactions,
  LeftOutSaveStatus,
  LoadTransactionsResult,
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionFilters,
  TransactionQuery,
  TransactionRecord,
  UpdateCategoryInput,
  UpdateCategoryResult,
  UpdateLeftOutInput,
  UpdateLeftOutResult,
} from "./transactions.types";

/** Typed values wait for a pause. Choices from a list apply at once. */
const TYPING_DELAY_MS = 300;

export interface TransactionExplorerProps {
  accounts: readonly TransactionAccountOption[] | null;
  categories: readonly TransactionCategoryOption[];
  /** The signal aborts when newer filters replace the request or the explorer unmounts. */
  onLoadPage: (
    query: TransactionQuery,
    signal: AbortSignal,
  ) => Promise<LoadTransactionsResult>;
  initialFilters?: TransactionFilters;
  onFiltersChange?: (filters: TransactionFilters) => void;
  onUpdateCategory?: (
    input: UpdateCategoryInput,
  ) => Promise<UpdateCategoryResult>;
  /** Without it, transactions cannot be left out here. */
  onUpdateLeftOut?: (input: UpdateLeftOutInput) => Promise<UpdateLeftOutResult>;
  /** Without it, the list cannot be downloaded. */
  onDownload?: DownloadTransactions;
  /** For a link to part of the list, which is below the spending. */
  startAtResults?: boolean;
}

/** The latest save of each transaction, which can outlive its dialog. */
function useSaves<Status extends { status: string }>() {
  type Save = Status & { transaction: TransactionRecord };
  const [saves, setSaves] = useState<Readonly<Record<string, Save>>>({});
  return {
    saves,
    record: (transaction: TransactionRecord, status: Status) =>
      setSaves((previous) => ({
        ...previous,
        [transaction.id]: { ...status, transaction },
      })),
    dismiss: (id: string) =>
      setSaves((previous) =>
        Object.fromEntries(
          Object.entries(previous).filter(([key]) => key !== id),
        ),
      ),
  };
}

/** A choice whose save failed, unless the transaction already shows it was saved. */
function unsettled(
  save: LeftOutSaveStatus | undefined,
  transaction: TransactionRecord,
): LeftOutSaveStatus | undefined {
  return save?.status === "failed" && save.leftOut === isLeftOut(transaction)
    ? undefined
    : save;
}

function UnsavedChange({
  subject,
  transaction,
  onReview,
  onDismiss,
}: {
  subject: string;
  transaction: TransactionRecord;
  onReview: () => void;
  onDismiss: () => void;
}) {
  return (
    <div role="alert" className={`${ERROR_BOX_CLASS} flex-wrap items-center`}>
      <AlertCircle size={18} className="shrink-0" aria-hidden />
      <p className="min-w-0 flex-1 basis-48 [overflow-wrap:anywhere]">
        {subject} {transaction.merchant ?? "Unknown merchant"} (
        {formatTransactionDate(transaction.date)},{" "}
        <TransactionAmount transaction={transaction} />) may not have been
        saved.
      </p>
      <button
        type="button"
        onClick={onReview}
        className={SECONDARY_BUTTON_CLASS}
      >
        Review
      </button>
      <button
        type="button"
        onClick={onDismiss}
        className={SECONDARY_BUTTON_CLASS}
      >
        Dismiss
      </button>
    </div>
  );
}

/** Loads its first page on mount. Give it a new key to start over with another source. */
export function TransactionExplorer({
  accounts,
  categories,
  onLoadPage,
  initialFilters = EMPTY_TRANSACTION_FILTERS,
  onFiltersChange,
  onUpdateCategory,
  onUpdateLeftOut,
  onDownload,
  startAtResults = false,
}: TransactionExplorerProps) {
  const [draft, setDraft] = useState(initialFilters);
  const [settledDateProblem, setSettledDateProblem] =
    useState<DateProblem | null>(null);
  const [dateFieldsKey, setDateFieldsKey] = useState(0);
  const [state, dispatch] = useReducer(explorerReducer, initialExplorerState);
  // A copy, so the dialog survives the list being replaced behind it.
  const [selected, setSelected] = useState<TransactionRecord | null>(null);
  const categorySaves = useSaves<CategorySaveStatus>();
  const leftOutSaves = useSaves<LeftOutSaveStatus>();

  const headingRef = useRef<HTMLHeadingElement>(null);
  const requestIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const typingTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const onLoadPageRef = useRef(onLoadPage);
  const stateRef = useRef(state);
  useEffect(() => {
    onLoadPageRef.current = onLoadPage;
    stateRef.current = state;
  });

  const request = useCallback(
    async (filters: TransactionFilters, cursor: string | null) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      const requestId = ++requestIdRef.current;
      dispatch(
        cursor === null
          ? { type: "queryStarted", requestId, filters }
          : { type: "moreStarted", requestId },
      );
      let result: LoadTransactionsResult;
      try {
        result = await onLoadPageRef.current(
          { filters, cursor },
          controller.signal,
        );
      } catch {
        result = {
          ok: false,
          error: "Transactions could not be loaded. Check your connection.",
        };
      }
      if (controller.signal.aborted) return;
      dispatch(
        result.ok
          ? { type: "pageLoaded", requestId, page: result.page }
          : { type: "loadFailed", requestId, error: result.error },
      );
    },
    [],
  );

  useEffect(() => {
    void request(initialFilters, null);
    return () => {
      abortRef.current?.abort();
      clearTimeout(typingTimerRef.current);
    };
  }, [request, initialFilters]);

  const explorerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!startAtResults) return;
    headingRef.current?.focus({ preventScroll: true });
    explorerRef.current?.scrollIntoView();
  }, [startAtResults]);

  function applyFilters(next: TransactionFilters) {
    clearTimeout(typingTimerRef.current);
    setSettledDateProblem(findDateProblem(next));
    const { applied } = stateRef.current;
    const resolved = resolveFilters(next, applied);
    if (!sameFilters(resolved, applied)) {
      onFiltersChange?.(resolved);
      void request(resolved, null);
    }
  }

  function changeFilters(change: Partial<TransactionFilters>) {
    const next = { ...draft, ...change };
    setDraft(next);
    clearTimeout(typingTimerRef.current);
    const typed =
      "search" in change || "dateFrom" in change || "dateTo" in change;
    if (typed) {
      typingTimerRef.current = setTimeout(
        () => applyFilters(next),
        TYPING_DELAY_MS,
      );
    } else {
      applyFilters(next);
    }
  }

  /** For buttons that disappear when used, so keyboard focus is not lost. */
  function replaceFilters(change: Partial<TransactionFilters>) {
    const next = { ...draft, ...change };
    setDraft(next);
    if ("dateFrom" in change) setDateFieldsKey((previous) => previous + 1);
    applyFilters(next);
    headingRef.current?.focus();
  }

  function showSaved(id: string, change: TransactionChange) {
    dispatch({ type: "changeSaved", transactionId: id, change });
    setSelected((previous) =>
      previous?.id === id ? { ...previous, ...change } : previous,
    );
  }

  async function saveCategory(
    transaction: TransactionRecord,
    categoryOverride: string | null,
  ) {
    const { id } = transaction;
    if (!onUpdateCategory || categorySaves.saves[id]?.status === "saving")
      return;
    const record = (status: CategorySaveStatus) =>
      categorySaves.record(transaction, status);

    // Always send, even if the value looks unchanged. An earlier save may have
    // succeeded without its response arriving, and repeating one is harmless.
    record({ status: "saving", categoryOverride });
    let result: UpdateCategoryResult;
    try {
      result = await onUpdateCategory({ transactionId: id, categoryOverride });
    } catch {
      result = {
        ok: false,
        error:
          "We could not confirm that the category was saved. Save it again to be sure.",
      };
    }
    if (!result.ok) {
      record({ status: "failed", categoryOverride, error: result.error });
      return;
    }
    showSaved(id, { categoryOverride });
    const stillMatches = matchesCategoryFilter(
      { ...transaction, categoryOverride },
      stateRef.current.applied.categoryId,
    );
    record({
      status: "saved",
      message: stillMatches
        ? "Category saved."
        : "Category saved. It no longer matches your category filter, so it will leave the list when results reload.",
    });
  }

  async function saveLeftOut(transaction: TransactionRecord, leftOut: boolean) {
    const { id } = transaction;
    if (!onUpdateLeftOut || leftOutSaves.saves[id]?.status === "saving") return;
    leftOutSaves.record(transaction, { status: "saving", leftOut });
    let result: UpdateLeftOutResult;
    try {
      result = await onUpdateLeftOut({ transactionId: id, leftOut });
    } catch {
      result = {
        ok: false,
        error:
          "We could not confirm that your choice was saved. Try it again to be sure.",
      };
    }
    if (!result.ok) {
      leftOutSaves.record(transaction, {
        status: "failed",
        leftOut,
        error: result.error,
      });
      return;
    }
    const { exclusion } = result;
    showSaved(id, { exclusion });
    leftOutSaves.record(transaction, {
      status: "saved",
      message: leftOut
        ? "Left out of income and spending."
        : exclusion
          ? "Brought back. It is still not counted, for the reason above."
          : "Brought back into income and spending.",
    });
  }

  function openTransaction(transaction: TransactionRecord) {
    for (const { saves, dismiss } of [categorySaves, leftOutSaves])
      if (saves[transaction.id]?.status === "saved") dismiss(transaction.id);
    setSelected(transaction);
  }

  // The browser returns focus to the row. If the list was replaced meanwhile,
  // focus is only lost once the dialog is gone, so check after it unmounts.
  const isOpen = selected !== null;
  useEffect(() => {
    if (!isOpen) return;
    const heading = headingRef.current;
    return () => {
      if (document.activeElement === document.body) heading?.focus();
    };
  }, [isOpen]);

  const unseenFailures = [
    ...Object.values(categorySaves.saves).map((save) => ({
      subject: "The category for",
      status: save.status,
      transaction: latestVersion(state, save.transaction),
      dismiss: categorySaves.dismiss,
    })),
    ...Object.values(leftOutSaves.saves).map((save) => {
      const transaction = latestVersion(state, save.transaction);
      return {
        subject: "Your choice to leave out or bring back",
        status: unsettled(save, transaction)?.status,
        transaction,
        dismiss: leftOutSaves.dismiss,
      };
    }),
  ].filter(
    ({ status, transaction }) =>
      status === "failed" && transaction.id !== selected?.id,
  );

  return (
    <div ref={explorerRef} className="scroll-mt-4 space-y-6">
      <TransactionFiltersForm
        filters={draft}
        accounts={accounts}
        categories={categories}
        dateProblem={
          settledDateProblem === findDateProblem(draft)
            ? settledDateProblem
            : null
        }
        dateFieldsKey={dateFieldsKey}
        onChange={changeFilters}
        onSubmit={() => applyFilters(draft)}
        onClear={() => replaceFilters(EMPTY_TRANSACTION_FILTERS)}
      />

      {unseenFailures.map(({ subject, transaction, dismiss }) => (
        <UnsavedChange
          key={subject + transaction.id}
          subject={subject}
          transaction={transaction}
          onReview={() => openTransaction(transaction)}
          onDismiss={() => {
            dismiss(transaction.id);
            headingRef.current?.focus();
          }}
        />
      ))}

      <TransactionResults
        state={state}
        accounts={accounts}
        categories={categories}
        headingRef={headingRef}
        onOpen={openTransaction}
        onLoadMore={() => {
          if (state.more !== "loading") {
            void request(state.applied, state.nextCursor);
          }
        }}
        onRetry={() => {
          void request(state.applied, null);
          headingRef.current?.focus();
        }}
        onRemoveFilter={(filter) => replaceFilters(filter.cleared)}
        onClearFilters={() => replaceFilters(EMPTY_TRANSACTION_FILTERS)}
        onDownload={onDownload}
      />

      {selected ? (
        <TransactionDetail
          key={selected.id}
          transaction={selected}
          accounts={accounts}
          categories={categories}
          save={categorySaves.saves[selected.id]}
          onSave={
            onUpdateCategory
              ? (categoryOverride) =>
                  void saveCategory(selected, categoryOverride)
              : undefined
          }
          leftOutSave={unsettled(leftOutSaves.saves[selected.id], selected)}
          onLeaveOut={
            onUpdateLeftOut
              ? (leftOut) => void saveLeftOut(selected, leftOut)
              : undefined
          }
          onClose={() => setSelected(null)}
        />
      ) : null}
    </div>
  );
}
