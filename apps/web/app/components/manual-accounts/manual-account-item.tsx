"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useTransition,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  AlertCircle,
  Archive,
  CalendarClock,
  ChevronDown,
  ChevronUp,
  History,
  Pencil,
} from "lucide-react";
import { balanceLabel } from "../accounts/balance-label";
import {
  formatTransactionDate,
  unsavedTransactions,
} from "../transactions/transactions.format";
import { Loading, Retry } from "../report";
import { BalanceGuidance, creditConfirmed } from "./balance-guidance";
import type {
  ManualAccountCallbacks,
  DatedBalanceDraft,
  ManualAccountRecord,
} from "./manual-accounts.types";
import {
  today,
  getAccountTypeLabel,
  isValidDecimalString,
  isZeroDecimalString,
  validateDatedBalance,
  validateRenameAccount,
} from "./manual-accounts.validation";

type AccountActionPanel = "none" | "rename" | "balance" | "archive";

interface ManualAccountItemProps extends Omit<
  ManualAccountCallbacks,
  "onCreateAccount"
> {
  account: ManualAccountRecord;
  onCancelPanel?: (panel: Exclude<AccountActionPanel, "none">) => void;
  onRetryHistory?: (id: string) => Promise<void>;
}

const INPUT_CLASS =
  "mt-1.5 block min-h-11 min-w-0 w-full rounded-xl border border-muted bg-white px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-soft disabled:text-ink/65 aria-[invalid=true]:border-error aria-[invalid=true]:bg-danger";

const LABEL_CLASS = "block text-sm font-medium text-ink";
const ERROR_CLASS = "mt-1.5 text-xs font-medium text-error";

export function ManualAccountItem({
  account,
  onRenameAccount,
  onRecordBalance,
  onArchiveAccount,
  onCancelPanel,
  onRetryHistory,
}: ManualAccountItemProps) {
  const idPrefix = useId();
  const isArchived = account.archivedAt !== null;

  const [activePanel, setActivePanel] = useState<AccountActionPanel>("none");
  const [loadingHistory, retryHistory] = useTransition();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [renameDraft, setRenameDraft] = useState(account.name);
  const [balanceDraft, setBalanceDraft] = useState<DatedBalanceDraft>({
    amount: "",
    asOfDate: today(),
    note: "",
  });
  const [panelError, setPanelError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [focusInvalidSeq, setFocusInvalidSeq] = useState(0);

  const renameTriggerRef = useRef<HTMLButtonElement>(null);
  const balanceTriggerRef = useRef<HTMLButtonElement>(null);
  const archiveTriggerRef = useRef<HTMLButtonElement>(null);
  const historyTriggerRef = useRef<HTMLButtonElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const renameFormRef = useRef<HTMLFormElement>(null);
  const balanceFormRef = useRef<HTMLFormElement>(null);
  const renameInputRef = useRef<HTMLInputElement>(null);
  const balanceAmountInputRef = useRef<HTMLInputElement>(null);
  const archiveCancelRef = useRef<HTMLButtonElement>(null);
  const restoreFocusTargetRef = useRef<AccountActionPanel | "history" | null>(
    null,
  );
  const invalidPanelRef = useRef<"rename" | "balance" | null>(null);
  const shouldFocusPanelRef = useRef(false);
  const isMountedRef = useRef(true);
  const operationIdRef = useRef(0);
  const inFlightRef = useRef(false);
  const panelSubmitRef = useRef<HTMLButtonElement>(null);
  const wasBusyRef = useRef(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (focusInvalidSeq === 0) return;
    const target = invalidPanelRef.current;
    invalidPanelRef.current = null;
    if (target === "rename" && activePanel === "rename") {
      renameFormRef.current
        ?.querySelector<HTMLElement>('[aria-invalid="true"]')
        ?.focus();
    } else if (target === "balance" && activePanel === "balance") {
      balanceFormRef.current
        ?.querySelector<HTMLElement>('[aria-invalid="true"]')
        ?.focus();
    }
  }, [focusInvalidSeq, activePanel]);

  useEffect(() => {
    if (!shouldFocusPanelRef.current) return;
    shouldFocusPanelRef.current = false;

    if (activePanel === "rename") {
      renameInputRef.current?.focus();
    } else if (activePanel === "balance") {
      balanceAmountInputRef.current?.focus();
    } else if (activePanel === "archive") {
      archiveCancelRef.current?.focus();
    } else if (restoreFocusTargetRef.current) {
      const target = restoreFocusTargetRef.current;
      restoreFocusTargetRef.current = null;
      if (target === "rename") renameTriggerRef.current?.focus();
      if (target === "balance") balanceTriggerRef.current?.focus();
      if (target === "archive") archiveTriggerRef.current?.focus();
      // A history that could not load has no History button.
      if (target === "history")
        (historyTriggerRef.current ?? headingRef.current)?.focus();
    }
  }, [activePanel]);

  useEffect(() => {
    // Saving disables the focused control, and some browsers then drop focus.
    if (wasBusyRef.current && !busy && document.activeElement === document.body)
      panelSubmitRef.current?.focus();
    wasBusyRef.current = busy;
  }, [busy]);

  function openPanel(panel: Exclude<AccountActionPanel, "none">) {
    if (isArchived || busy || inFlightRef.current) return;
    operationIdRef.current += 1;
    if (activePanel !== "none" && activePanel !== panel) {
      onCancelPanel?.(activePanel);
    }
    setPanelError(null);
    setFieldErrors({});
    setStatusMessage(null);
    if (panel === "rename") {
      setRenameDraft(account.name);
    }
    if (panel === "balance") {
      setBalanceDraft({
        amount: "",
        asOfDate: today(),
        note: "",
      });
    }
    shouldFocusPanelRef.current = true;
    setActivePanel(panel);
  }

  function closePanel(
    restoreFocus: boolean,
    explicitTarget?: AccountActionPanel | "history",
    reason: "cancel" | "complete" = "cancel",
  ) {
    operationIdRef.current += 1;
    if (reason === "cancel" && activePanel !== "none") {
      onCancelPanel?.(activePanel);
    }
    if (restoreFocus && (explicitTarget || activePanel !== "none")) {
      restoreFocusTargetRef.current = explicitTarget ?? activePanel;
      shouldFocusPanelRef.current = true;
    }
    setPanelError(null);
    setFieldErrors({});
    setActivePanel("none");
  }

  function handlePanelKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key === "Escape" && !busy && !inFlightRef.current) {
      event.preventDefault();
      closePanel(true);
    }
  }

  async function handleRenameSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || inFlightRef.current) return;

    setPanelError(null);
    const validation = validateRenameAccount(account.name, renameDraft);
    if (!validation.ok) {
      setFieldErrors(validation.errors);
      invalidPanelRef.current = "rename";
      setFocusInvalidSeq((prev) => prev + 1);
      setPanelError("Please fix the account name and try again.");
      return;
    }

    setFieldErrors({});

    const submittedOpId = ++operationIdRef.current;
    inFlightRef.current = true;
    setBusy(true);
    try {
      const result = await onRenameAccount({
        accountId: account.id,
        name: validation.value,
      });
      if (!isMountedRef.current) return;
      if (!result.ok) {
        if (operationIdRef.current !== submittedOpId) return;
        setPanelError(result.error);
        if (result.fieldErrors) {
          setFieldErrors(result.fieldErrors);
          invalidPanelRef.current = "rename";
          setFocusInvalidSeq((prev) => prev + 1);
        }
        return;
      }
      setStatusMessage(result.message);
      // Do not close or reset if the user switched panels or started a newer draft.
      if (operationIdRef.current === submittedOpId) {
        closePanel(true, "rename", "complete");
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      if (!isMountedRef.current || operationIdRef.current !== submittedOpId) {
        return;
      }
      setPanelError("Could not rename account. Your input was kept.");
    } finally {
      inFlightRef.current = false;
      if (isMountedRef.current) {
        setBusy(false);
      }
    }
  }

  async function handleBalanceSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || inFlightRef.current) return;

    setPanelError(null);
    const validation = validateDatedBalance(account.currency, balanceDraft);
    if (!validation.ok) {
      setFieldErrors(validation.errors);
      invalidPanelRef.current = "balance";
      setFocusInvalidSeq((prev) => prev + 1);
      setPanelError("Please fix the highlighted fields and try again.");
      return;
    }

    setFieldErrors({});
    if (
      !creditConfirmed(
        event.currentTarget,
        account.accountType,
        validation.value.amount,
      )
    )
      return;

    const submittedOpId = ++operationIdRef.current;
    inFlightRef.current = true;
    setBusy(true);
    try {
      const result = await onRecordBalance({
        accountId: account.id,
        ...validation.value,
      });
      if (!isMountedRef.current) return;
      if (!result.ok) {
        if (operationIdRef.current !== submittedOpId) return;
        setPanelError(result.error);
        if (result.fieldErrors) {
          setFieldErrors(result.fieldErrors);
          invalidPanelRef.current = "balance";
          setFocusInvalidSeq((prev) => prev + 1);
        }
        return;
      }
      setStatusMessage(result.message);
      if (operationIdRef.current === submittedOpId) {
        closePanel(true, "balance", "complete");
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      if (!isMountedRef.current || operationIdRef.current !== submittedOpId) {
        return;
      }
      setPanelError("Could not record balance update. Your entries were kept.");
    } finally {
      inFlightRef.current = false;
      if (isMountedRef.current) {
        setBusy(false);
      }
    }
  }

  async function handleArchiveConfirm() {
    if (busy || inFlightRef.current) return;
    setPanelError(null);

    const submittedOpId = ++operationIdRef.current;
    inFlightRef.current = true;
    setBusy(true);
    try {
      const result = await onArchiveAccount({ accountId: account.id });
      if (!isMountedRef.current) return;
      if (!result.ok) {
        if (operationIdRef.current !== submittedOpId) return;
        setPanelError(result.error);
        return;
      }
      setStatusMessage(result.message);
      // If the card stays mounted (e.g. All filter), focus the surviving History button.
      if (operationIdRef.current === submittedOpId) {
        closePanel(true, "history", "complete");
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      if (!isMountedRef.current || operationIdRef.current !== submittedOpId) {
        return;
      }
      setPanelError(
        "Could not confirm the archive. Reload and check the account.",
      );
    } finally {
      inFlightRef.current = false;
      if (isMountedRef.current) {
        setBusy(false);
      }
    }
  }

  const currentBalance = account.currentBalance;
  const isZeroBalance =
    currentBalance?.amount != null &&
    isZeroDecimalString(currentBalance.amount);
  const trimmedDraftAmount = balanceDraft.amount.trim();
  const draftAmountValid =
    trimmedDraftAmount.length > 0 && isValidDecimalString(trimmedDraftAmount);

  const headingId = `${idPrefix}-heading`;
  const renameInputId = `${idPrefix}-rename-input`;
  const renameErrorId = `${idPrefix}-rename-error`;
  const balanceAmountId = `${idPrefix}-balance-amount`;
  const balanceAmountErrorId = `${idPrefix}-balance-amount-error`;
  const balanceDateId = `${idPrefix}-balance-date`;
  const balanceDateErrorId = `${idPrefix}-balance-date-error`;
  const balanceNoteId = `${idPrefix}-balance-note`;
  const balanceNoteErrorId = `${idPrefix}-balance-note-error`;
  const archiveTitleId = `${idPrefix}-archive-title`;
  const archiveDescId = `${idPrefix}-archive-desc`;
  const historyPanelId = `${idPrefix}-history`;

  return (
    <article
      aria-labelledby={headingId}
      className={`min-w-0 rounded-3xl border p-5 transition-colors [overflow-wrap:anywhere] sm:p-6 ${
        isArchived ? "border-ink/12 bg-soft" : "border-ink/10 bg-white"
      }`}
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                account.classification === "asset"
                  ? "bg-mint text-ink"
                  : "bg-ivory text-warning"
              }`}
            >
              {account.classification === "asset" ? "Asset" : "Debt"}
            </span>
            <span className="rounded-full border border-ink/15 bg-ivory px-2.5 py-0.5 text-xs text-muted">
              {getAccountTypeLabel(account.accountType)}
            </span>
            <span className="rounded-full border border-ink/15 bg-ivory px-2.5 py-0.5 text-xs font-medium tracking-wide text-ink">
              {account.currency}
            </span>
            {isArchived ? (
              <span className="rounded-full bg-soft px-2.5 py-0.5 text-xs font-medium text-ink">
                Archived · History retained
              </span>
            ) : null}
          </div>

          <h3
            id={headingId}
            ref={headingRef}
            tabIndex={-1}
            className="mt-2.5 w-fit rounded-lg font-semibold text-2xl tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
          >
            {account.name}
          </h3>
          {account.institutionName || account.mask ? (
            <p className="mt-0.5 text-xs text-muted tabular-nums">
              {[
                account.institutionName,
                account.mask && `Ends in ${account.mask}`,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          ) : null}
        </div>

        <div className="min-w-0 sm:text-right">
          {currentBalance === null ? (
            <div>
              <p className="text-lg font-medium text-muted">Unavailable</p>
              {!account.historyFailed && (
                <p className="text-xs text-muted">No balance recorded</p>
              )}
            </div>
          ) : (
            <div>
              <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                <span className="text-2xl font-medium tracking-tight text-ink tabular-nums">
                  {balanceLabel(account.accountType, currentBalance)}
                </span>
                {isZeroBalance ? (
                  <span className="rounded-full bg-mint px-2 py-0.5 text-xs font-medium text-ink">
                    Zero balance
                  </span>
                ) : null}
              </div>
              <p className="mt-1 text-xs text-muted">
                {currentBalance.amount === null ? "Unknown on " : "As of "}
                <time dateTime={currentBalance.asOfDate}>
                  {formatTransactionDate(currentBalance.asOfDate)}
                </time>
                {currentBalance.note ? ` · ${currentBalance.note}` : ""}
              </p>
            </div>
          )}
        </div>
      </div>

      {isArchived && account.archivedAt ? (
        <p className="mt-3 rounded-2xl border border-ink/10 bg-ivory px-3.5 py-2.5 text-xs leading-5 text-muted">
          Archived on{" "}
          <time dateTime={account.archivedAt}>
            {account.archivedAt.length === 10
              ? formatTransactionDate(account.archivedAt)
              : new Date(account.archivedAt).toLocaleDateString("en-US", {
                  month: "short",
                  day: "numeric",
                  year: "numeric",
                })}
          </time>
          . Its history is kept below and this account is excluded from current
          totals.
        </p>
      ) : null}

      {account.unsavedTransactions ? (
        <p className="mt-3 rounded-2xl bg-caution px-3.5 py-2.5 text-sm text-warning">
          Partial: {unsavedTransactions(account.unsavedTransactions)}.
          {currentBalance?.amount != null &&
            " The balance comes from the bank."}
        </p>
      ) : null}

      {statusMessage ? (
        <p
          role="status"
          aria-live="polite"
          className="mt-4 rounded-2xl border border-action bg-soft px-3.5 py-2.5 text-sm text-ink"
        >
          {statusMessage}
        </p>
      ) : null}

      <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-ink/8 pt-4">
        {!account.readOnly && !isArchived && (
          <>
            <button
              ref={renameTriggerRef}
              type="button"
              disabled={busy}
              aria-expanded={activePanel === "rename"}
              onClick={() =>
                activePanel === "rename"
                  ? closePanel(false)
                  : openPanel("rename")
              }
              className="inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full border border-muted bg-white px-2.5 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
            >
              <Pencil size={14} aria-hidden />
              Rename
            </button>

            <button
              ref={balanceTriggerRef}
              type="button"
              disabled={busy}
              aria-expanded={activePanel === "balance"}
              onClick={() =>
                activePanel === "balance"
                  ? closePanel(false)
                  : openPanel("balance")
              }
              className="inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full border border-muted bg-white px-2.5 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
            >
              <CalendarClock size={14} aria-hidden />
              Update balance
            </button>
          </>
        )}
        {(!account.readOnly || account.archivable) && !isArchived && (
          <button
            ref={archiveTriggerRef}
            type="button"
            disabled={busy}
            aria-expanded={activePanel === "archive"}
            onClick={() =>
              activePanel === "archive"
                ? closePanel(false)
                : openPanel("archive")
            }
            className="inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full border border-warning bg-white px-2.5 py-1.5 text-xs font-medium text-warning transition-colors hover:bg-caution focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-warning disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
          >
            <Archive size={14} aria-hidden />
            Archive
          </button>
        )}
        {loadingHistory ? (
          <Loading name="History" />
        ) : account.historyFailed && onRetryHistory ? (
          <Retry
            name={`History for ${account.name}`}
            retry={() => {
              // This button goes away while the history loads.
              headingRef.current?.focus();
              retryHistory(() => onRetryHistory(account.id));
            }}
          />
        ) : (
          <button
            ref={historyTriggerRef}
            type="button"
            aria-expanded={historyOpen}
            aria-controls={historyOpen ? historyPanelId : undefined}
            onClick={() => setHistoryOpen((prev) => !prev)}
            className="ml-auto inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full px-2.5 py-1.5 text-xs font-medium text-muted transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <History size={14} aria-hidden />
            History ({account.balanceHistory.length})
            {historyOpen ? (
              <ChevronUp size={14} aria-hidden />
            ) : (
              <ChevronDown size={14} aria-hidden />
            )}
          </button>
        )}
      </div>

      {activePanel === "rename" ? (
        <form
          ref={renameFormRef}
          onSubmit={handleRenameSubmit}
          onKeyDown={handlePanelKeyDown}
          noValidate
          className="mt-4 rounded-2xl border border-ink/15 bg-ivory p-4"
        >
          <h4 className="text-sm font-semibold text-ink">Rename account</h4>
          {panelError ? (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-xl border border-error bg-danger px-3 py-2 text-xs text-error"
            >
              <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />
              <span>{panelError}</span>
            </div>
          ) : null}
          <fieldset disabled={busy} className="min-w-0 mt-3">
            <label htmlFor={renameInputId} className={LABEL_CLASS}>
              New account name
            </label>
            <input
              ref={renameInputRef}
              id={renameInputId}
              required
              type="text"
              value={renameDraft}
              onChange={(event) => {
                setRenameDraft(event.target.value);
                setFieldErrors({});
              }}
              aria-invalid={Boolean(fieldErrors.name)}
              aria-describedby={fieldErrors.name ? renameErrorId : undefined}
              autoComplete="off"
              className={INPUT_CLASS}
            />
            {fieldErrors.name ? (
              <p id={renameErrorId} role="alert" className={ERROR_CLASS}>
                {fieldErrors.name}
              </p>
            ) : null}
          </fieldset>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              ref={panelSubmitRef}
              type="submit"
              disabled={busy}
              className="min-h-11 cursor-pointer rounded-full bg-action px-4 py-2 text-xs font-medium text-ivory hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
            >
              {busy ? "Saving…" : "Save name"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => closePanel(true)}
              className="min-h-11 cursor-pointer rounded-full border border-muted bg-white px-4 py-2 text-xs font-medium text-ink hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
            >
              Cancel
            </button>
          </div>
        </form>
      ) : null}

      {activePanel === "balance" ? (
        <form
          ref={balanceFormRef}
          onSubmit={handleBalanceSubmit}
          onKeyDown={handlePanelKeyDown}
          noValidate
          className="mt-4 rounded-2xl border border-ink/15 bg-ivory p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-ink">Update balance</h4>
            <span className="rounded-full border border-ink/15 bg-white px-2.5 py-0.5 text-xs font-medium text-ink">
              Currency: {account.currency}
            </span>
          </div>
          <p className="mt-1 text-xs leading-5 text-muted">
            An entry on the same date corrects that balance. Other dates stay in
            history.
          </p>

          {panelError ? (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-xl border border-error bg-danger px-3 py-2 text-xs text-error"
            >
              <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />
              <span>{panelError}</span>
            </div>
          ) : null}

          <fieldset disabled={busy} className="min-w-0 mt-3 space-y-3">
            <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
              <div>
                <label htmlFor={balanceAmountId} className={LABEL_CLASS}>
                  Balance ({account.currency})
                </label>
                <input
                  ref={balanceAmountInputRef}
                  id={balanceAmountId}
                  required
                  type="text"
                  value={balanceDraft.amount}
                  onChange={(event) => {
                    setBalanceDraft((prev) => ({
                      ...prev,
                      amount: event.target.value,
                    }));
                    setFieldErrors((prev) => {
                      const next = { ...prev };
                      delete next.amount;
                      return next;
                    });
                  }}
                  placeholder="0.00"
                  aria-invalid={Boolean(fieldErrors.amount)}
                  aria-describedby={
                    fieldErrors.amount ? balanceAmountErrorId : undefined
                  }
                  autoComplete="off"
                  className={`${INPUT_CLASS} tabular-nums`}
                />
                {draftAmountValid ? (
                  <p className="mt-1 text-xs text-muted tabular-nums">
                    {balanceLabel(account.accountType, {
                      amount: trimmedDraftAmount,
                      currency: account.currency,
                    })}
                  </p>
                ) : null}
                {fieldErrors.amount ? (
                  <p
                    id={balanceAmountErrorId}
                    role="alert"
                    className={ERROR_CLASS}
                  >
                    {fieldErrors.amount}
                  </p>
                ) : null}
              </div>

              <div>
                <label htmlFor={balanceDateId} className={LABEL_CLASS}>
                  As-of date
                </label>
                <input
                  id={balanceDateId}
                  required
                  type="date"
                  max={today()}
                  value={balanceDraft.asOfDate}
                  onChange={(event) => {
                    setBalanceDraft((prev) => ({
                      ...prev,
                      asOfDate: event.target.value,
                    }));
                    setFieldErrors((prev) => {
                      const next = { ...prev };
                      delete next.asOfDate;
                      return next;
                    });
                  }}
                  aria-invalid={Boolean(fieldErrors.asOfDate)}
                  aria-describedby={
                    fieldErrors.asOfDate ? balanceDateErrorId : undefined
                  }
                  className={`${INPUT_CLASS} tabular-nums`}
                />
                {fieldErrors.asOfDate ? (
                  <p
                    id={balanceDateErrorId}
                    role="alert"
                    className={ERROR_CLASS}
                  >
                    {fieldErrors.asOfDate}
                  </p>
                ) : null}
              </div>
            </div>

            <div>
              <div className="mb-3 text-sm text-muted">
                <BalanceGuidance
                  kind={account.accountType}
                  amount={balanceDraft.amount}
                  currency={account.currency}
                  name={account.name}
                />
              </div>
              <label htmlFor={balanceNoteId} className={LABEL_CLASS}>
                Note <span className="font-normal text-muted">(optional)</span>
              </label>
              <input
                id={balanceNoteId}
                type="text"
                value={balanceDraft.note}
                onChange={(event) => {
                  setBalanceDraft((prev) => ({
                    ...prev,
                    note: event.target.value,
                  }));
                  setFieldErrors((prev) => {
                    const next = { ...prev };
                    delete next.note;
                    return next;
                  });
                }}
                aria-invalid={Boolean(fieldErrors.note)}
                aria-describedby={
                  fieldErrors.note ? balanceNoteErrorId : undefined
                }
                placeholder="e.g. Monthly statement correction"
                autoComplete="off"
                className={INPUT_CLASS}
              />
              {fieldErrors.note ? (
                <p id={balanceNoteErrorId} role="alert" className={ERROR_CLASS}>
                  {fieldErrors.note}
                </p>
              ) : null}
            </div>
          </fieldset>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              ref={panelSubmitRef}
              type="submit"
              disabled={busy}
              className="min-h-11 cursor-pointer rounded-full bg-action px-4 py-2 text-xs font-medium text-ivory hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
            >
              {busy ? "Saving…" : "Save balance update"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => closePanel(true)}
              className="min-h-11 cursor-pointer rounded-full border border-muted bg-white px-4 py-2 text-xs font-medium text-ink hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
            >
              Cancel
            </button>
          </div>
        </form>
      ) : null}

      {activePanel === "archive" ? (
        <div
          role="alertdialog"
          aria-labelledby={archiveTitleId}
          aria-describedby={archiveDescId}
          onKeyDown={handlePanelKeyDown}
          className="mt-4 rounded-2xl border border-warning bg-caution p-4"
        >
          <h4
            id={archiveTitleId}
            className="text-sm font-semibold text-warning"
          >
            Archive {account.name}?
          </h4>
          <p
            id={archiveDescId}
            className="mt-1.5 text-xs leading-5 text-warning"
          >
            History is retained. Archiving removes this account from current
            totals.
          </p>

          {panelError ? (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-xl border border-error bg-danger px-3 py-2 text-xs text-error"
            >
              <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />
              <span>{panelError}</span>
            </div>
          ) : null}

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              ref={archiveCancelRef}
              type="button"
              disabled={busy}
              onClick={() => closePanel(true)}
              className="min-h-11 cursor-pointer rounded-full border border-muted bg-white px-4 py-2 text-xs font-medium text-ink hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 disabled:border-dashed"
            >
              Cancel
            </button>
            <button
              ref={panelSubmitRef}
              type="button"
              disabled={busy}
              onClick={handleArchiveConfirm}
              className="min-h-11 cursor-pointer rounded-full bg-warning px-4 py-2 text-xs font-medium text-white hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-warning disabled:cursor-not-allowed disabled:bg-muted"
            >
              {busy ? "Archiving…" : "Confirm archive"}
            </button>
          </div>
        </div>
      ) : null}

      {historyOpen && !account.historyFailed ? (
        <div
          id={historyPanelId}
          className="mt-4 rounded-2xl border border-ink/10 bg-ivory p-4"
        >
          <p className="text-xs font-medium text-muted">
            Balance history shows the latest entry for each date.
          </p>
          {account.balanceHistory.length === 0 ? (
            <p className="mt-2.5 text-xs text-muted">
              No balances recorded yet.
            </p>
          ) : (
            <ul className="mt-3 divide-y divide-ink/8">
              {account.balanceHistory.map((snapshot, index) => (
                <li
                  key={`${snapshot.asOfDate}-${snapshot.amount}-${index}`}
                  className="flex flex-col gap-1 py-2.5 text-sm sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <time
                      dateTime={snapshot.asOfDate}
                      className="font-medium text-ink tabular-nums"
                    >
                      {formatTransactionDate(snapshot.asOfDate)}
                    </time>
                    {snapshot.note ? (
                      <p className="text-xs text-muted">{snapshot.note}</p>
                    ) : null}
                  </div>
                  <div className="flex items-center gap-2 sm:justify-end">
                    <span className="font-medium text-ink tabular-nums">
                      {balanceLabel(account.accountType, snapshot)}
                    </span>
                    {snapshot.amount !== null &&
                    isZeroDecimalString(snapshot.amount) ? (
                      <span className="rounded-full bg-mint px-2 py-0.5 text-[11px] font-medium text-ink">
                        Zero
                      </span>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}
    </article>
  );
}
