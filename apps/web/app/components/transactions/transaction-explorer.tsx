"use client";

import {
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { flushSync } from "react-dom";
import Link from "next/link";
import { Retry } from "../report";
import { AlertCircle, Check, Ellipsis, ListChecks, X } from "lucide-react";
import { Feedback } from "../feedback";
import { CategoryPicker } from "./category-picker";
import { ChangeSelection } from "./change-selection";
import { DownloadControl } from "./download-control";
import { TransactionDetail } from "./transaction-detail";
import {
  explorerReducer,
  initialExplorerState,
  latestVersion,
  type TransactionChange,
} from "./transaction-explorer.state";
import { TransactionFiltersForm } from "./transaction-filters";
import {
  TransactionAmount,
  otherSide,
  transactionSign,
} from "./transaction-sign";
import { TransactionResults } from "./transaction-results";
import { hasLeft, reloadPages } from "./reload-pages";
import { repeatsOf } from "./repeats";
import {
  recurringPath,
  type OpenPayment,
  type Recurring,
} from "../overview/payments";
import type { BillResult, BillSource } from "../bills/draft";
import { transferKey } from "./transfer-choice";
import {
  EMPTY_TRANSACTION_FILTERS,
  describeActiveFilters,
  findDateProblem,
  matchesCategoryFilter,
  resolveFilters,
  sameFilters,
  type DateProblem,
} from "./transactions.filters";
import {
  categoryLabel,
  countTransactions,
  effectiveCategory,
  formatTransactionDate,
  isLeftOut,
  totalName,
  transactionName,
} from "./transactions.format";
import {
  ERROR_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "./transactions.styles";
import { MAX_SELECTED } from "./transactions.types";
import type {
  AnsweredElsewhere,
  AddCategory,
  AnswerCardInput,
  AnswerCardResult,
  AnswerTransfer,
  AnswerTransferInput,
  CardSaveStatus,
  CategorySaveStatus,
  DownloadTransactions,
  LeftOutSaveStatus,
  LoadTransactionsResult,
  RuleChoice,
  RuleSaveStatus,
  RuleSource,
  SaveRuleResult,
  SelectionSource,
  SettledChange,
  TransactionAccountOption,
  TransactionCategoryOption,
  TransactionFilters,
  TransactionQuery,
  TransactionRecord,
  TransferSaveStatus,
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
  /** Without it, the owner can only choose among those there are. */
  onAddCategory?: AddCategory;
  onUpdateCategory?: (
    input: UpdateCategoryInput,
  ) => Promise<UpdateCategoryResult>;
  /** Without it, transactions cannot be left out here. */
  onUpdateLeftOut?: (input: UpdateLeftOutInput) => Promise<UpdateLeftOutResult>;
  /** Without it, nothing asks about cards that aren't linked. */
  onAnswerCard?: (input: AnswerCardInput) => Promise<AnswerCardResult>;
  /** Without it, the list cannot be downloaded. */
  onDownload?: DownloadTransactions;
  /** Without it, the details do not ask about transfers. */
  onAnswerTransfer?: AnswerTransfer;
  changed?: AnsweredElsewhere;
  /** What the API said to an answer about a card that was given beside the list. */
  answeredCard?: AnswerCardResult;
  /** Marks the payments that repeat. Left out until it is known. */
  recurring?: Recurring | null;
  onOpenPayment?: OpenPayment;
  /** Without it, the schedule of a payment can't be set here. */
  bills?: BillSource;
  /** Without it, a category cannot be used for similar transactions. */
  rules?: RuleSource;
  /** Without it, only one transaction can be changed at a time. */
  selection?: SelectionSource;
  importLink?: ReactNode;
  review?: ReactNode;
  reviewCount?: number;
  retryRecurring?: () => void;
  /** For a link to part of the list. */
  startAtResults?: boolean;
}

function settledChange({
  exclusion,
  transfers,
  ruleCategory,
  unlinkedCard,
}: TransactionRecord): SettledChange {
  return { exclusion, transfers, ruleCategory, unlinkedCard };
}

function without<T>(entries: Readonly<Record<string, T>>, key: string) {
  return Object.fromEntries(
    Object.entries(entries).filter(([name]) => name !== key),
  );
}

/** The latest save of each transaction, which can outlive its dialog. */
function useSaves<Status extends { status: string }>() {
  type Save = Status & { transaction: TransactionRecord };
  const [saves, setSaves] = useState<Readonly<Record<string, Save>>>({});
  return {
    saves,
    /** The key says what was saved, where a transaction can have several. */
    record: (
      transaction: TransactionRecord,
      status: Status,
      key = transaction.id,
    ) =>
      setSaves((previous) => ({
        ...previous,
        [key]: { ...status, transaction },
      })),
    /** Forgets a save that a later one replaced, unless it is on its way. */
    settle: useCallback(
      (key: string) =>
        setSaves((previous) =>
          previous[key]?.status === "saving"
            ? previous
            : without(previous, key),
        ),
      [],
    ),
    dismiss: (key: string) => setSaves((previous) => without(previous, key)),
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

/** The same for an answer, which can also be given in the list of pairs to review. */
function isUnsettled(
  save: TransferSaveStatus,
  { transfers = [] }: TransactionRecord,
): boolean {
  const pair = transfers.find(
    (transfer) => transferKey(transfer) === transferKey(save),
  );
  return save.status === "failed" && save.accepted !== (pair?.accepted ?? null);
}

function UnsavedChange({
  subject,
  transaction,
  accounts,
  categories,
  onReview,
  onDismiss,
}: {
  subject: string;
  transaction: TransactionRecord;
  accounts: readonly TransactionAccountOption[] | null;
  categories: readonly TransactionCategoryOption[];
  onReview: () => void;
  onDismiss: () => void;
}) {
  return (
    <div role="alert" className={`${ERROR_BOX_CLASS} flex-wrap items-center`}>
      <AlertCircle size={18} className="shrink-0" aria-hidden />
      <p className="min-w-0 flex-1 basis-48 [overflow-wrap:anywhere]">
        {subject}{" "}
        {transactionName(
          transaction,
          transactionSign(transaction, accounts, categories),
        )}{" "}
        ({formatTransactionDate(transaction.date)},{" "}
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
  onAddCategory,
  onUpdateCategory,
  onUpdateLeftOut,
  onAnswerCard,
  onDownload,
  onAnswerTransfer,
  changed,
  answeredCard,
  rules,
  selection,
  startAtResults = false,
  importLink,
  review,
  reviewCount,
  retryRecurring,
  recurring,
  onOpenPayment,
  bills,
}: TransactionExplorerProps) {
  const [draft, setDraft] = useState(initialFilters);
  const [settledDateProblem, setSettledDateProblem] =
    useState<DateProblem | null>(null);
  const [dateFieldsKey, setDateFieldsKey] = useState(0);
  const [state, dispatch] = useReducer(explorerReducer, initialExplorerState);
  // The row as it was opened, so the dialog survives the list being replaced behind it.
  const [opened, setOpened] = useState<TransactionRecord | null>(null);
  const selected = opened && latestVersion(state, opened);
  const origin = useRef<HTMLElement | null>(null);
  const other = selected
    ? otherSide(selected, new Map(state.items.map((item) => [item.id, item])))
    : undefined;
  const categorySaves = useSaves<CategorySaveStatus>();
  const leftOutSaves = useSaves<LeftOutSaveStatus>();
  const ruleSaves = useSaves<RuleSaveStatus>();
  const transferSaves = useSaves<TransferSaveStatus>();
  const cardSaves = useSaves<CardSaveStatus>();
  const billSaves = useSaves<{ status: "saving" | "failed" }>();
  const [received, setReceived] = useState(recurring);
  const [lastKnown, setLastKnown] = useState(recurring);
  const settleTransfer = transferSaves.settle;

  const moreId = useId();
  const headingRef = useRef<HTMLHeadingElement>(null);
  const requestIdRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const typingTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(
    undefined,
  );
  const onLoadPageRef = useRef(onLoadPage);
  const stateRef = useRef(state);
  // One that was just made is in the list by the time that it is saved.
  const categoriesRef = useRef(categories);
  useEffect(() => {
    onLoadPageRef.current = onLoadPage;
    stateRef.current = state;
    categoriesRef.current = categories;
  });

  /** Null once a newer request took over, or the explorer is gone. */
  const read = useCallback(
    async (
      load: (
        source: TransactionExplorerProps["onLoadPage"],
        signal: AbortSignal,
      ) => Promise<LoadTransactionsResult>,
    ) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      let result: LoadTransactionsResult;
      try {
        result = await load(onLoadPageRef.current, controller.signal);
      } catch {
        result = {
          ok: false,
          error: "Transactions could not be loaded. Check your connection.",
        };
      }
      return controller.signal.aborted ? null : result;
    },
    [],
  );

  const request = useCallback(
    async (filters: TransactionFilters, cursor: string | null) => {
      const requestId = ++requestIdRef.current;
      dispatch(
        cursor === null
          ? { type: "queryStarted", requestId, filters }
          : { type: "moreStarted", requestId },
      );
      const result = await read((load, signal) =>
        load({ filters, cursor }, signal),
      );
      if (!result) return;
      dispatch(
        result.ok
          ? { type: "pageLoaded", requestId, page: result.page }
          : { type: "loadFailed", requestId, error: result.error },
      );
    },
    [read],
  );

  /**
   * After a change: the same rows and their totals, replaced together in place. Answers
   * with them, unless they could not be read or something newer replaced them.
   */
  const refresh = useCallback(
    async (another = false) => {
      const { phase, applied, items, more: loading } = stateRef.current;
      if (phase !== "ready") return request(applied, null);
      // The next page may have been on its way.
      const more = another || loading === "loading";
      const requestId = ++requestIdRef.current;
      dispatch({ type: "refreshStarted", requestId, more });
      const result = await read((load, signal) =>
        reloadPages(load, applied, items.length + (more ? 1 : 0), signal),
      );
      if (!result) return;
      dispatch(
        result.ok
          ? { type: "refreshed", requestId, page: result.page }
          : { type: "refreshFailed", requestId, error: result.error },
      );
      return result.ok ? result.page : undefined;
    },
    [read, request],
  );

  useEffect(() => {
    void request(initialFilters, null);
    return () => {
      abortRef.current?.abort();
      clearTimeout(typingTimerRef.current);
    };
  }, [request, initialFilters]);

  useEffect(() => {
    if (!changed) return;
    // It replaces an earlier answer from the details, also one that failed.
    if (!changed.unconfirmed) settleTransfer(transferKey(changed));
    for (const transaction of changed.transactions)
      dispatch({
        type: "changeSaved",
        transactionId: transaction.id,
        change: settledChange(transaction),
      });
    void refresh();
  }, [changed, settleTransfer, refresh]);

  useEffect(() => {
    if (!answeredCard) return;
    if (answeredCard.ok)
      for (const transaction of answeredCard.transactions)
        dispatch({
          type: "changeSaved",
          transactionId: transaction.id,
          change: settledChange(transaction),
        });
    // Payments that arrived since are only in a list that is read again.
    if (answeredCard.ok || answeredCard.outdated) void refresh();
  }, [answeredCard, refresh]);

  const [view, setView] = useState<"All" | "Needs review" | "Recurring">("All");
  // Ticks belong to the filters that they were made under. Other ones start again.
  const [ticks, setTicks] = useState<{
    filters: TransactionFilters;
    ids: ReadonlySet<string>;
  } | null>(null);
  const [changing, setChanging] = useState<readonly string[] | null>(null);
  const [changedMessage, setChangedMessage] = useState("");
  const [picking, setPicking] = useState<TransactionRecord | null>(null);
  // The last category that was chosen for one transaction, and what it had before.
  const [moved, setMoved] = useState<{
    transaction: TransactionRecord;
    before: string | null;
    message: string;
    undoing?: boolean;
  } | null>(null);
  const [news, setNews] = useState("");
  const [moreOpen, setMoreOpen] = useState(false);
  // What became of a file is told in "More", so it stays open until then.
  const [downloading, setDownloading] = useState(false);
  const moreRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const doneRef = useRef<HTMLButtonElement>(null);

  function tick(ids: Iterable<string>) {
    setChangedMessage("");
    setTicks({ filters: state.applied, ids: new Set(ids) });
  }

  function stopSelecting() {
    setTicks(null);
    setChangedMessage("");
  }

  const reviewing = view === "Needs review";
  const recurringOnly = view === "Recurring";
  useEffect(() => {
    function followLink() {
      setView(location.hash === "#review" ? "Needs review" : "All");
    }
    followLink();
    window.addEventListener("hashchange", followLink);
    return () => window.removeEventListener("hashchange", followLink);
  }, []);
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
      forgetMove();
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

  function chooseView(next: typeof view) {
    if (location.hash === "#review" && next !== "Needs review")
      history.replaceState(
        history.state,
        "",
        location.pathname + location.search,
      );
    setView(next);
  }

  /** Back to every transaction. It changes nothing about them. */
  function clearFilters() {
    chooseView("All");
    stopSelecting();
    setDraft(EMPTY_TRANSACTION_FILTERS);
    setDateFieldsKey((previous) => previous + 1);
    applyFilters(EMPTY_TRANSACTION_FILTERS);
    searchRef.current?.focus();
  }

  function showSaved(id: string, change: TransactionChange) {
    dispatch({ type: "changeSaved", transactionId: id, change });
  }

  function showChanged(transactions: readonly TransactionRecord[]) {
    for (const transaction of transactions)
      showSaved(transaction.id, settledChange(transaction));
  }

  async function saveCategory(
    transaction: TransactionRecord,
    categoryOverride: string | null,
    undo = false,
  ) {
    const { id } = transaction;
    if (!onUpdateCategory || categorySaves.saves[id]?.status === "saving")
      return;
    if (undo) setMoved((last) => last && { ...last, undoing: true });
    else setMoved(null);
    setNews("");
    const record = (status: CategorySaveStatus) =>
      categorySaves.record(transaction, status);

    ruleSaves.settle(id);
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
      setMoved((last) => last && { ...last, undoing: false });
      return;
    }
    showSaved(id, { categoryOverride, ...result.change });
    showChanged(result.others ?? []);
    const { categoryId, watch } = stateRef.current.applied;
    const refreshed = refresh();
    const stillMatches = matchesCategoryFilter(
      { ...transaction, categoryOverride },
      categoryId,
    );
    // Only the API knows what belongs to a watch.
    const page = watch && stillMatches ? await refreshed : undefined;
    const left = !!page && hasLeft(page, transaction);
    const now = categoryLabel(
      effectiveCategory({ ...transaction, ...result.change, categoryOverride }),
      categoriesRef.current,
    );
    const same = categoryOverride === transaction.categoryOverride;
    const name = transactionName(transaction);
    const message = [
      same
        ? `${name} is in ${now}.`
        : `${name} moved ${undo ? "back " : ""}to ${now}.`,
      !stillMatches
        ? "It no longer matches your category filter, so it leaves the list."
        : left &&
          watch &&
          `It is no longer part of ${watch.name}, so it leaves the list.`,
    ]
      .filter(Boolean)
      .join(" ");
    record({ status: "saved", message });
    // The details say it themselves while they are open.
    if (openedRef.current !== id) setNews(message);
    // Choosing the same again leaves nothing to take back.
    if (undo || same) {
      // Undo goes away with the focus on it, which then belongs to the row.
      const focused = lastFocus.current;
      lastFocus.current = null;
      flushSync(() =>
        // Another one can have moved while this was on its way.
        setMoved((last) => (last?.transaction.id === id ? null : last)),
      );
      if (document.activeElement !== document.body) lastFocus.current = focused;
      else if (undo) focusRow(id);
    } else
      setMoved({ transaction, before: transaction.categoryOverride, message });
  }

  /** The row itself, or the results if a change took it out of the list. */
  function focusRow(id: string) {
    const row = explorerRef.current?.querySelector<HTMLElement>(
      `[data-transaction-id="${CSS.escape(id)}"]`,
    );
    (row ?? headingRef.current)?.focus({ preventScroll: true });
  }

  /** Something else happened since, so it is no longer the last change. */
  function forgetMove() {
    setMoved(null);
    setNews("");
  }

  function undoCategory() {
    if (!moved) return;
    const transaction = latestVersion(state, moved.transaction);
    void saveCategory(transaction, moved.before, true);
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
    const { exclusion, unlinkedCard } = result;
    showSaved(id, { exclusion, unlinkedCard });
    // Also for the other payments to its card, which say how many there are.
    void refresh();
    const total = totalName(transaction, categories);
    leftOutSaves.record(transaction, {
      status: "saved",
      message: leftOut
        ? `No longer in ${total}.`
        : exclusion
          ? `Choice saved. This still does not count in ${total} for the reason above.`
          : `Counted in ${total} again.`,
    });
  }

  async function answerTransfer(
    transaction: TransactionRecord,
    input: AnswerTransferInput,
  ) {
    const key = transferKey(input);
    if (!onAnswerTransfer || transferSaves.saves[key]?.status === "saving")
      return;
    transferSaves.record(transaction, { status: "saving", ...input }, key);
    const result = await onAnswerTransfer(input);
    if (result.ok) showChanged(result.transactions);
    if (result.ok || result.unconfirmed) void refresh();
    transferSaves.record(
      transaction,
      result.ok
        ? { status: "saved", ...input }
        : {
            status: "failed",
            ...input,
            error: result.error,
            unconfirmed: result.unconfirmed,
          },
      key,
    );
  }

  async function answerCard(
    transaction: TransactionRecord,
    counted: boolean,
    payments: number,
  ) {
    const { id } = transaction;
    if (!onAnswerCard || cardSaves.saves[id]?.status === "saving") return;
    cardSaves.record(transaction, { status: "saving" });
    let result: AnswerCardResult;
    try {
      result = await onAnswerCard({ transactionId: id, counted, payments });
    } catch {
      result = {
        ok: false,
        error:
          "We could not confirm that your answer was saved. Try it again to be sure.",
      };
    }
    if (result.ok) showChanged(result.transactions);
    if (result.ok || result.outdated) void refresh();
    cardSaves.record(
      transaction,
      result.ok
        ? { status: "saved" }
        : { status: "failed", error: result.error },
    );
  }

  async function saveRule(transaction: TransactionRecord, choice: RuleChoice) {
    const { id } = transaction;
    if (!rules || ruleSaves.saves[id]?.status === "saving") return;
    forgetMove();
    // It also settles an earlier choice for this one alone.
    categorySaves.settle(id);
    ruleSaves.record(transaction, { status: "saving", ...choice });
    let result: SaveRuleResult;
    try {
      result = await rules.save({ transactionId: id, ...choice });
    } catch {
      result = {
        ok: false,
        error:
          "We could not confirm that your choice was saved. Try it again to be sure.",
      };
    }
    if (!result.ok) {
      ruleSaves.record(transaction, {
        status: "failed",
        ...choice,
        error: result.error,
      });
      return;
    }
    showSaved(id, result.transaction);
    showChanged(result.others);
    const label = categoryLabel(choice.category, categories);
    ruleSaves.record(transaction, {
      status: "saved",
      message: `Saved. ${
        choice.agreedChanges
          ? `${countTransactions(choice.agreedChanges)} changed to ${label}. `
          : ""
      }New ones that contain “${choice.keyword}” will be ${label}.`,
    });
    // Any row on screen can have the same keyword.
    void refresh();
  }

  /** The details can be closed before the answer arrives. */
  async function saveBill(
    transaction: TransactionRecord,
    save: Promise<BillResult>,
  ) {
    billSaves.record(transaction, { status: "saving" });
    const result = await save;
    if (result.ok) {
      billSaves.dismiss(transaction.id);
      // The list that is read again after it may not arrive.
      setLastKnown(result.list);
    } else billSaves.record(transaction, { status: "failed" });
    return result;
  }

  function openTransaction(transaction: TransactionRecord) {
    if (billSaves.saves[transaction.id]?.status === "failed")
      billSaves.dismiss(transaction.id);
    for (const { saves, dismiss } of [categorySaves, ruleSaves, leftOutSaves])
      if (saves[transaction.id]?.status === "saved") dismiss(transaction.id);
    for (const [key, save] of Object.entries(transferSaves.saves))
      if (save.status === "saved") transferSaves.dismiss(key);
    forgetMove();
    if (!opened && document.activeElement instanceof HTMLElement)
      origin.current = document.activeElement;
    setOpened(transaction);
  }

  // The browser returns focus to the row. If the list was replaced meanwhile,
  // focus is only lost once the dialog is gone, so check after it unmounts.
  const isOpen = selected !== null;
  const openedRef = useRef<string>(undefined);
  useEffect(() => {
    openedRef.current = opened?.id;
  });
  useEffect(() => {
    if (!isOpen) return;
    const heading = headingRef.current;
    const opener = origin.current;
    return () => {
      if (document.activeElement === document.body && opener?.isConnected)
        opener.focus();
      if (document.activeElement === document.body) heading?.focus();
    };
  }, [isOpen]);

  // A change can take the row that has focus out of the list.
  const lastFocus = useRef<Element | null>(null);
  useEffect(() => {
    if (document.activeElement !== document.body) return;
    if (!lastFocus.current || lastFocus.current.isConnected) return;
    lastFocus.current = null;
    headingRef.current?.focus({ preventScroll: true });
  }, [state.items]);

  const unseenFailures = [
    ...Object.entries(categorySaves.saves).map(([key, save]) => ({
      key,
      subject: "The category for",
      status: save.status,
      transaction: latestVersion(state, save.transaction),
      dismiss: () => categorySaves.dismiss(key),
    })),
    ...Object.entries(ruleSaves.saves).map(([key, save]) => ({
      key,
      subject: "The category for this and similar ones, from",
      status: save.status,
      transaction: latestVersion(state, save.transaction),
      dismiss: () => ruleSaves.dismiss(key),
    })),
    ...Object.entries(leftOutSaves.saves).map(([key, save]) => {
      const transaction = latestVersion(state, save.transaction);
      return {
        key,
        subject: `Your ${totalName(transaction, categories)} choice for`,
        status: unsettled(save, transaction)?.status,
        transaction,
        dismiss: () => leftOutSaves.dismiss(key),
      };
    }),
    ...Object.entries(transferSaves.saves).map(([key, save]) => {
      const transaction = latestVersion(state, save.transaction);
      return {
        key,
        subject: "Your answer about a transfer for",
        status: isUnsettled(save, transaction) ? save.status : undefined,
        transaction,
        dismiss: () => transferSaves.dismiss(key),
      };
    }),
    ...Object.entries(cardSaves.saves).map(([key, save]) => ({
      key,
      subject: "Your answer about the card in",
      // On the list, the row says so itself.
      status: state.items.some(({ id }) => id === key)
        ? undefined
        : save.status,
      transaction: latestVersion(state, save.transaction),
      dismiss: () => cardSaves.dismiss(key),
    })),
    ...Object.entries(billSaves.saves).map(([key, save]) => ({
      key,
      subject: "The schedule for",
      status: save.status,
      transaction: latestVersion(state, save.transaction),
      dismiss: () => billSaves.dismiss(key),
    })),
  ].filter(
    ({ status, transaction }) =>
      status === "failed" &&
      transaction.id !== selected?.id &&
      transaction.id !== picking?.id,
  );

  const repeats = useMemo(() => repeatsOf(recurring), [recurring]);
  // The details keep the last list, so that a form in them outlives a failed reload.
  if (recurring !== received) {
    setReceived(recurring);
    if (recurring) setLastKnown(recurring);
  }
  const known = useMemo(() => repeatsOf(lastKnown), [lastKnown]);
  // Only rows on screen, so that the number is what the person can see.
  const chosen = state.items
    .filter(
      ({ id }) =>
        ticks?.filters === state.applied &&
        ticks.ids.has(id) &&
        (!recurringOnly || repeats?.has(id)),
    )
    .map(({ id }) => id);

  return (
    <div
      ref={explorerRef}
      onFocus={({ target }) => (lastFocus.current = target)}
      className="scroll-mt-4 space-y-3"
    >
      {(importLink || onDownload || selection) && (
        <>
          <button
            ref={moreRef}
            type="button"
            aria-expanded={moreOpen}
            aria-controls={moreId}
            aria-disabled={downloading}
            onClick={() => downloading || setMoreOpen(!moreOpen)}
            className={`${SECONDARY_BUTTON_CLASS} absolute right-0 bottom-full mb-2 border-transparent sm:mb-4.5`}
          >
            More
            <Ellipsis size={18} aria-hidden />
          </button>
          <div
            id={moreId}
            hidden={!moreOpen}
            className="flex flex-wrap gap-2 rounded-[1.75rem] bg-white p-3 [&[hidden]]:hidden"
          >
            {importLink}
            {onDownload && !recurringOnly && (
              <DownloadControl
                filters={state.applied}
                hasResults={
                  state.phase !== "failed" &&
                  (state.phase === "loading" ||
                    state.items.length > 0 ||
                    state.nextCursor !== null)
                }
                onDownload={async (request) => {
                  setDownloading(true);
                  try {
                    return await onDownload(request);
                  } finally {
                    setDownloading(false);
                  }
                }}
              />
            )}
            {selection && !ticks && state.items.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  tick([]);
                  if (!downloading) setMoreOpen(false);
                  headingRef.current?.focus();
                }}
                className={SECONDARY_BUTTON_CLASS}
              >
                <ListChecks size={16} aria-hidden />
                Select multiple
              </button>
            )}
          </div>
        </>
      )}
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
        onRemove={replaceFilters}
        narrowed={
          view !== "All" ||
          describeActiveFilters(draft, accounts, categories).length > 0
        }
        onClear={clearFilters}
        searchRef={searchRef}
      />

      <div className="flex flex-wrap items-center gap-1 empty:hidden">
        {(review || retryRecurring || recurring) && (
          <div
            role="group"
            aria-label="Transaction views"
            className="flex flex-wrap gap-1"
          >
            {(["All", "Needs review", "Recurring"] as const).map((choice) => {
              if (choice === "Needs review" && !review) return null;
              if (choice === "Recurring" && !retryRecurring && !recurring)
                return null;
              const active = view === choice;
              return (
                <button
                  key={choice}
                  type="button"
                  aria-pressed={active}
                  onClick={() => {
                    chooseView(choice);
                    if (ticks) tick([]);
                  }}
                  className={`inline-flex cursor-pointer min-h-11 min-w-11 items-center justify-center gap-1 rounded-full px-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink sm:px-4 ${active ? "bg-ink text-white" : "text-ink hover:bg-white"}`}
                >
                  {active && <Check size={14} aria-hidden />}
                  {choice}
                  {choice === "Needs review" &&
                    !!reviewCount &&
                    ` ${reviewCount}`}
                </button>
              );
            })}
          </div>
        )}
      </div>
      {/* Keep pending answers mounted when switching views. */}
      {review && <div hidden={!reviewing}>{review}</div>}
      {recurringOnly &&
        (recurring === null && retryRecurring ? (
          <Retry name="Recurring payments" retry={retryRecurring} />
        ) : !recurring ? (
          <p role="status">Loading recurring payments…</p>
        ) : (
          <p className="text-sm text-muted">
            Loaded rows only · Up to 12 per payment.{" "}
            <Link
              href={recurringPath}
              className="inline-flex min-h-11 items-center text-action underline focus-visible:outline-2 focus-visible:outline-offset-2"
            >
              All recurring payments
            </Link>
          </p>
        ))}
      {unseenFailures.map(({ key, subject, transaction, dismiss }) => (
        <UnsavedChange
          key={subject + key}
          subject={subject}
          transaction={transaction}
          accounts={accounts}
          categories={categories}
          onReview={() => openTransaction(transaction)}
          onDismiss={() => {
            dismiss();
            headingRef.current?.focus();
          }}
        />
      ))}

      <p role="status" className="sr-only">
        {news}
      </p>
      {(!recurringOnly || recurring) && (
        <TransactionResults
          recurringOnly={recurringOnly}
          withTotals={!reviewing}
          state={state}
          repeats={repeats}
          accounts={accounts}
          categories={categories}
          headingRef={headingRef}
          onOpen={openTransaction}
          onLoadMore={() => {
            if (state.more === "loading") return;
            // After a change, the rows on screen have to be replaced as well.
            if (state.refresh !== "idle") void refresh(true);
            else void request(state.applied, state.nextCursor);
          }}
          onRefresh={() => {
            void refresh();
            headingRef.current?.focus();
          }}
          onRetry={() => {
            void request(state.applied, null);
            headingRef.current?.focus();
          }}
          onChangeCategory={onUpdateCategory && setPicking}
          start={importLink}
          feedback={
            moved && moved.transaction.id !== selected?.id
              ? {
                  id: moved.transaction.id,
                  shown: (
                    <Feedback
                      announce={false}
                      busy={moved.undoing}
                      onUndo={undoCategory}
                      onDismiss={() => {
                        flushSync(forgetMove);
                        focusRow(moved.transaction.id);
                      }}
                    >
                      {moved.message}
                    </Feedback>
                  ),
                }
              : undefined
          }
          selection={
            ticks && selection
              ? {
                  ids: new Set(chosen),
                  full: chosen.length >= MAX_SELECTED,
                  onToggle: (id) =>
                    tick(
                      chosen.includes(id)
                        ? chosen.filter((other) => other !== id)
                        : [...chosen, id],
                    ),
                }
              : undefined
          }
        />
      )}

      {ticks && selection && (
        <div
          role="group"
          aria-label="Selected transactions"
          className="sticky bottom-[calc(min(4rem,72px)+0.75rem+env(safe-area-inset-bottom))] z-10 flex flex-wrap items-center gap-2 rounded-[1.75rem] border border-ink/10 bg-white p-3 pl-5 shadow-lg lg:bottom-4"
        >
          <p role="status" className="grow text-sm font-semibold">
            {changedMessage ||
              `${chosen.length} selected${chosen.length >= MAX_SELECTED ? ", the most at once" : ""}`}
          </p>
          {chosen.length > 0 && (
            <button
              type="button"
              aria-haspopup="dialog"
              onClick={(event) => {
                event.currentTarget.focus();
                setChanging(chosen);
              }}
              className={PRIMARY_BUTTON_CLASS}
            >
              Change category
            </button>
          )}
          <button
            ref={doneRef}
            type="button"
            onClick={() => {
              flushSync(stopSelecting);
              moreRef.current?.focus();
            }}
            className={SECONDARY_BUTTON_CLASS}
          >
            {changedMessage ? (
              "Done"
            ) : (
              <>
                <span className="max-sm:sr-only">Cancel</span>
                <X size={18} aria-hidden className="sm:hidden" />
              </>
            )}
          </button>
        </div>
      )}
      {changing && selection && (
        <ChangeSelection
          chosen={changing}
          categories={categories}
          source={selection}
          onSaved={(transactions, message, ids) => {
            for (const transaction of transactions)
              showSaved(transaction.id, transaction);
            for (const id of ids) {
              categorySaves.settle(id);
              ruleSaves.settle(id);
            }
            forgetMove();
            tick([]);
            setChangedMessage(message);
            void refresh();
          }}
          onOutdated={() => void refresh()}
          onClose={() => {
            setChanging(null);
            // After a save, the button that opened it is gone.
            requestAnimationFrame(() => {
              if (document.activeElement === document.body)
                doneRef.current?.focus();
            });
          }}
        />
      )}
      {picking && (
        <CategoryPicker
          transaction={latestVersion(state, picking)}
          categories={categories}
          save={categorySaves.saves[picking.id]}
          onSave={(category) =>
            void saveCategory(latestVersion(state, picking), category)
          }
          onClose={() => setPicking(null)}
        />
      )}

      {selected ? (
        <TransactionDetail
          key={selected.id}
          repeat={known.get(selected.id)}
          onOpenPayment={onOpenPayment}
          // Until the list is known, this one could already be in it.
          bills={
            bills && lastKnown
              ? {
                  preview: bills.preview,
                  save: (input) => saveBill(selected, bills.save(input)),
                  remove: (id) => saveBill(selected, bills.remove(id)),
                }
              : undefined
          }
          other={other}
          onSwitch={openTransaction}
          transaction={selected}
          accounts={accounts}
          categories={categories}
          onAddCategory={onAddCategory}
          save={categorySaves.saves[selected.id]}
          onSave={
            onUpdateCategory
              ? (categoryOverride) =>
                  void saveCategory(selected, categoryOverride)
              : undefined
          }
          undo={
            moved?.transaction.id === selected.id
              ? { to: moved.before, run: undoCategory }
              : undefined
          }
          ruleSave={ruleSaves.saves[selected.id]}
          onPreviewRule={rules?.preview}
          onSaveRule={
            rules ? (choice) => void saveRule(selected, choice) : undefined
          }
          leftOutSave={unsettled(leftOutSaves.saves[selected.id], selected)}
          onLeaveOut={
            onUpdateLeftOut
              ? (leftOut) => void saveLeftOut(selected, leftOut)
              : undefined
          }
          cardSave={cardSaves.saves[selected.id]}
          onAnswerCard={
            onAnswerCard
              ? (counted, payments) =>
                  void answerCard(selected, counted, payments)
              : undefined
          }
          transferSaves={transferSaves.saves}
          onAnswerTransfer={
            onAnswerTransfer
              ? (input) => void answerTransfer(selected, input)
              : undefined
          }
          onClose={() => setOpened(null)}
        />
      ) : null}
    </div>
  );
}
