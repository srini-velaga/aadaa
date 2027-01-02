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
  History,
  Pencil,
  RotateCcw,
} from "lucide-react";
import Link from "next/link";
import { holdsCash } from "../cash-ahead/model";
import { FORECAST } from "../cash-flow-view/return";
import { BalanceHistory } from "./balance-history";
import { CardRewards } from "../card-rewards/rewards";
import { AccountIcon } from "../account-icon";
import { ImportLink } from "../csv-import/import-link";
import { balanceLabel } from "../accounts/balance-label";
import { exactMoney } from "../overview/format";
import {
  formatTransactionDate,
  unsavedTransactions,
} from "../transactions/transactions.format";
import {
  ERROR_BOX_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
} from "../transactions/transactions.styles";
import { Loading, Retry } from "../report";
import {
  ACTION_BUTTON_CLASS,
  ARCHIVE_BUTTON_CLASS,
  CONFIRM_ARCHIVE_CLASS,
  FIELD_ERROR_CLASS,
  PANEL_CLASS,
  SAVE_BUTTON_CLASS,
} from "./styles";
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
  validateDatedBalance,
  validateRenameAccount,
} from "./manual-accounts.validation";

type AccountActionPanel = "none" | "rename" | "balance" | "archive" | "restore";

interface ManualAccountItemProps extends Omit<
  ManualAccountCallbacks,
  "onCreateAccount"
> {
  account: ManualAccountRecord;
  /** On the tile of its bank, where there is little room and nothing to edit. */
  inBank?: boolean;
  onRetryHistory?: (id: string) => Promise<void>;
  /** Links to the import of a file, which only signed-in owners have. */
  canImport?: boolean;
}

export function ManualAccountItem({
  account,
  onNickname,
  onRenameAccount,
  onRecordBalance,
  onArchiveAccount,
  onRestoreAccount,
  onOpenForecast,
  inBank = false,
  onRetryHistory,
  canImport = false,
}: ManualAccountItemProps) {
  const idPrefix = useId();
  const isArchived = account.archivedAt !== null;

  const [activePanel, setActivePanel] = useState<AccountActionPanel>("none");
  const [loadingHistory, retryHistory] = useTransition();
  const [historyOpen, setHistoryOpen] = useState(false);
  const original = account.originalName ?? account.name;
  const [renameDraft, setRenameDraft] = useState(original);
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
  const headingRef = useRef<HTMLHeadingElement>(null);
  const renameFormRef = useRef<HTMLFormElement>(null);
  const balanceFormRef = useRef<HTMLFormElement>(null);
  const renameInputRef = useRef<HTMLInputElement>(null);
  const balanceAmountInputRef = useRef<HTMLInputElement>(null);
  const archiveCancelRef = useRef<HTMLButtonElement>(null);
  const restoreFocusTargetRef = useRef<AccountActionPanel | null>(null);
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
    } else if (activePanel === "archive" || activePanel === "restore") {
      archiveCancelRef.current?.focus();
    } else if (restoreFocusTargetRef.current) {
      const target = restoreFocusTargetRef.current;
      restoreFocusTargetRef.current = null;
      if (target === "rename") renameTriggerRef.current?.focus();
      if (target === "balance") balanceTriggerRef.current?.focus();
      if (target === "archive" || target === "restore")
        archiveTriggerRef.current?.focus();
    }
  }, [activePanel]);

  useEffect(() => {
    // Saving disables the focused control, and some browsers then drop focus.
    if (wasBusyRef.current && !busy && document.activeElement === document.body)
      panelSubmitRef.current?.focus();
    wasBusyRef.current = busy;
  }, [busy]);

  function openPanel(panel: Exclude<AccountActionPanel, "none">) {
    if (isArchived !== (panel === "restore") || busy || inFlightRef.current)
      return;
    operationIdRef.current += 1;
    setPanelError(null);
    setFieldErrors({});
    setStatusMessage(null);
    if (panel === "rename") {
      setRenameDraft(original);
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
    explicitTarget?: AccountActionPanel,
  ) {
    operationIdRef.current += 1;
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
    const validation = validateRenameAccount(original, renameDraft);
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
        closePanel(true, "rename");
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
        closePanel(true, "balance");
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

  /** Once it is done the account moves to another list, which tells what was done. */
  async function move(action: typeof onArchiveAccount, unclear: string) {
    if (busy || inFlightRef.current) return;
    setPanelError(null);

    const submittedOpId = ++operationIdRef.current;
    inFlightRef.current = true;
    setBusy(true);
    try {
      const result = await action({ accountId: account.id });
      if (!isMountedRef.current) return;
      if (!result.ok) {
        if (operationIdRef.current !== submittedOpId) return;
        setPanelError(result.error);
      }
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      if (!isMountedRef.current || operationIdRef.current !== submittedOpId) {
        return;
      }
      setPanelError(unclear);
    } finally {
      inFlightRef.current = false;
      if (isMountedRef.current) {
        setBusy(false);
      }
    }
  }

  const handleArchiveConfirm = () =>
    move(
      onArchiveAccount,
      "Could not confirm the archive. Reload and check the account.",
    );

  const handleRestore = () =>
    onRestoreAccount &&
    move(
      onRestoreAccount,
      "Could not confirm that it is back. Reload and check the account.",
    );
  const moves = activePanel === "archive" || activePanel === "restore";

  const currentBalance = account.currentBalance;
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

  const Heading = inBank ? "h4" : "h3";
  const canEdit = !account.readOnly && !isArchived;
  const canArchive = canEdit || (account.archivable && !isArchived);
  // One that a bank's account goes on with comes back with the answer about it.
  const canRestore = isArchived && !!onRestoreAccount && !account.continuedBy;
  const hasHistory =
    !loadingHistory && !(account.historyFailed && onRetryHistory);
  const historyToggle = {
    "aria-expanded": historyOpen,
    "aria-controls": historyOpen ? historyPanelId : undefined,
    onClick: () => setHistoryOpen((open) => !open),
  };

  return (
    <article
      aria-labelledby={headingId}
      className={`min-w-0 [overflow-wrap:anywhere] ${inBank ? "py-3" : "py-4"}`}
    >
      <div
        className={`flex flex-wrap items-center gap-y-1 ${inBank ? "gap-x-1" : "gap-x-3.5"}`}
      >
        {inBank ? null : <AccountIcon kind={account.accountType} />}
        <div className="flex min-w-0 grow basis-40 flex-wrap items-center justify-between gap-x-4">
          <div className="min-w-0 grow basis-20">
            <Heading
              id={headingId}
              ref={headingRef}
              tabIndex={-1}
              className="w-fit rounded-lg font-bold focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
            >
              {account.name}
            </Heading>
            <p className="text-sm text-muted tabular-nums">
              {[
                getAccountTypeLabel(account.accountType),
                // A bank's own tile already names the bank.
                !inBank && account.institutionName,
                // It breaks before these words, not in them.
                account.mask && `Ends\u00a0in\u00a0${account.mask}`,
                // Without an amount nothing else tells its currency.
                !currentBalance?.amount && account.currency,
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>
          <div className="ml-auto text-right">
            <p
              className={`font-bold tabular-nums ${inBank ? "" : "text-lg"} ${currentBalance?.amount ? "" : "text-muted"}`}
            >
              {balanceLabel(account.accountType, currentBalance)}
            </p>
            {currentBalance ? (
              <p className="text-sm text-muted">
                {currentBalance.amount === null ? "Unknown on " : "As of "}
                <time dateTime={currentBalance.asOfDate}>
                  {formatTransactionDate(currentBalance.asOfDate)}
                </time>
                {currentBalance.note ? ` · ${currentBalance.note}` : ""}
              </p>
            ) : account.historyFailed ? null : (
              <p className="text-sm text-muted">No balance recorded</p>
            )}
          </div>
        </div>
        {inBank && hasHistory ? (
          <button
            type="button"
            aria-label={`History of ${account.name}`}
            {...historyToggle}
            className="-mr-3 ml-auto grid size-11 shrink-0 cursor-pointer place-items-center rounded-full text-muted transition-colors hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <ChevronDown
              size={20}
              aria-hidden
              className={historyOpen ? "rotate-180" : ""}
            />
          </button>
        ) : null}
      </div>

      {account.accountType === "credit_card" && !isArchived && (
        <CardRewards id={account.id} />
      )}
      {onOpenForecast &&
        holdsCash({
          kind: account.accountType,
          archived_at: account.archivedAt,
          currency: account.currency,
        }) && (
          <Link
            href={FORECAST}
            prefetch={false}
            onNavigate={() => onOpenForecast(account.id)}
            className="inline-flex min-h-11 items-center gap-1 rounded-lg text-sm font-medium underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            Next 30 days
          </Link>
        )}
      {account.archivedAt ? (
        <p className="mt-2 text-sm leading-6 text-muted">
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
          . Its history is kept, and it{" "}
          {account.stillCounts
            ? "counts until your bank’s first balance arrives."
            : "does not count in your totals."}
        </p>
      ) : null}

      {account.unsavedTransactions ? (
        <p className="mt-2 rounded-2xl bg-caution px-3.5 py-2.5 text-sm text-warning">
          Partial: {unsavedTransactions(account.unsavedTransactions)}.
          {currentBalance?.amount != null &&
            " The balance comes from the bank."}
        </p>
      ) : null}

      {statusMessage ? (
        <p
          role="status"
          aria-live="polite"
          className="mt-3 rounded-2xl border border-action bg-white px-3.5 py-2.5 text-sm text-ink"
        >
          {statusMessage}
        </p>
      ) : null}

      {canEdit || canArchive || !(inBank && hasHistory) ? (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {canEdit && (
            <>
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
                className={ACTION_BUTTON_CLASS}
              >
                <CalendarClock size={16} aria-hidden />
                Update balance
              </button>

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
                className={ACTION_BUTTON_CLASS}
              >
                <Pencil size={16} aria-hidden />
                Rename
              </button>
              {canImport && (
                <ImportLink
                  accountId={account.id}
                  className={ACTION_BUTTON_CLASS}
                />
              )}
            </>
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
          ) : inBank ? null : (
            <button
              type="button"
              {...historyToggle}
              className={ACTION_BUTTON_CLASS}
            >
              <History size={16} aria-hidden />
              History
            </button>
          )}
          {canRestore && (
            <button
              ref={archiveTriggerRef}
              type="button"
              disabled={busy}
              aria-expanded={
                account.mayBeTwice ? activePanel === "restore" : undefined
              }
              onClick={() =>
                !account.mayBeTwice
                  ? void handleRestore()
                  : activePanel === "restore"
                    ? closePanel(false)
                    : openPanel("restore")
              }
              className={ACTION_BUTTON_CLASS}
            >
              <RotateCcw size={16} aria-hidden />
              {busy ? "Restoring…" : "Restore"}
            </button>
          )}
          {canArchive && (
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
              className={ARCHIVE_BUTTON_CLASS}
            >
              <Archive size={16} aria-hidden />
              Archive
            </button>
          )}
        </div>
      ) : null}

      {isArchived && !moves && panelError ? (
        <div role="alert" className={`${ERROR_BOX_CLASS} mt-3`}>
          <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />
          <span>{panelError}</span>
        </div>
      ) : null}

      {activePanel === "rename" ? (
        <form
          ref={renameFormRef}
          onSubmit={handleRenameSubmit}
          onKeyDown={handlePanelKeyDown}
          noValidate
          className={PANEL_CLASS}
        >
          <h4 className="font-bold">Rename account</h4>
          {panelError ? (
            <div role="alert" className={`${ERROR_BOX_CLASS} mt-3`}>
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
              <p id={renameErrorId} role="alert" className={FIELD_ERROR_CLASS}>
                {fieldErrors.name}
              </p>
            ) : null}
          </fieldset>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <button
              ref={panelSubmitRef}
              type="submit"
              disabled={busy}
              className={SAVE_BUTTON_CLASS}
            >
              {busy ? "Saving…" : "Save name"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => closePanel(true)}
              className={ACTION_BUTTON_CLASS}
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
          className={PANEL_CLASS}
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="font-bold">Update balance</h4>
            <span className="rounded-full border border-ink/15 bg-white px-3 py-1 text-sm">
              Currency: {account.currency}
            </span>
          </div>
          <p className="mt-1 text-sm leading-6 text-muted">
            An entry on the same date corrects that balance. Other dates stay in
            history.
          </p>

          {panelError ? (
            <div role="alert" className={`${ERROR_BOX_CLASS} mt-3`}>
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
                  <p className="mt-1 text-sm text-muted tabular-nums">
                    {balanceLabel(
                      account.accountType,
                      {
                        amount: trimmedDraftAmount,
                        currency: account.currency,
                      },
                      exactMoney,
                    )}
                  </p>
                ) : null}
                {fieldErrors.amount ? (
                  <p
                    id={balanceAmountErrorId}
                    role="alert"
                    className={FIELD_ERROR_CLASS}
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
                    className={FIELD_ERROR_CLASS}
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
                <p
                  id={balanceNoteErrorId}
                  role="alert"
                  className={FIELD_ERROR_CLASS}
                >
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
              className={SAVE_BUTTON_CLASS}
            >
              {busy ? "Saving…" : "Save balance update"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => closePanel(true)}
              className={ACTION_BUTTON_CLASS}
            >
              Cancel
            </button>
          </div>
        </form>
      ) : null}

      {moves ? (
        <div
          role="alertdialog"
          aria-labelledby={archiveTitleId}
          aria-describedby={archiveDescId}
          onKeyDown={handlePanelKeyDown}
          className={
            isArchived
              ? "mt-4 rounded-2xl border border-warning bg-caution p-4 text-warning"
              : PANEL_CLASS
          }
        >
          <h4 id={archiveTitleId} className="font-bold">
            {isArchived ? "Restore" : "Archive"} {account.name}?
          </h4>
          <p id={archiveDescId} className="mt-1.5 text-sm leading-6">
            {isArchived
              ? `aadaa already reads ${account.institutionName} again. If this account is there too, its money counts twice.`
              : "It disappears from Overview and its totals. Past transactions stay in your history, and you can restore it under “Archived accounts”."}
          </p>

          {panelError ? (
            <div role="alert" className={`${ERROR_BOX_CLASS} mt-3`}>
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
              className={ACTION_BUTTON_CLASS}
            >
              Cancel
            </button>
            <button
              ref={panelSubmitRef}
              type="button"
              disabled={busy}
              onClick={() =>
                void (isArchived ? handleRestore() : handleArchiveConfirm())
              }
              className={isArchived ? CONFIRM_ARCHIVE_CLASS : SAVE_BUTTON_CLASS}
            >
              {isArchived
                ? busy
                  ? "Restoring…"
                  : "Restore anyway"
                : busy
                  ? "Archiving…"
                  : "Archive account"}
            </button>
          </div>
        </div>
      ) : null}

      {historyOpen && !account.historyFailed ? (
        <div id={historyPanelId} className={PANEL_CLASS}>
          {onNickname && account.originalName !== undefined && (
            <NicknameEditor account={account} save={onNickname} />
          )}
          <BalanceHistory {...account} />
        </div>
      ) : null}
    </article>
  );
}

function NicknameEditor({
  account,
  save,
}: {
  account: ManualAccountRecord;
  save: NonNullable<ManualAccountCallbacks["onNickname"]>;
}) {
  const [draft, setDraft] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const trigger = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const label = account.nickname ? "Edit nickname" : "Add nickname";
  const editing = draft !== undefined;
  useEffect(() => {
    if (editing) input.current?.focus();
  }, [editing]);
  function close() {
    setDraft(undefined);
    setError("");
    trigger.current?.focus();
  }
  async function submit(value: string) {
    if (saving) return;
    if ([...value.trim()].length > 100) {
      setError("Use up to 100 characters.");
      input.current?.focus();
      return;
    }
    setSaving(true);
    setError("");
    try {
      const result = await save(account.id, value.trim());
      if (!result.ok) {
        setError(result.error);
        return;
      }
      setMessage(result.message);
      close();
    } catch {
      setError("We could not confirm the change. Try again.");
    } finally {
      setSaving(false);
    }
  }
  return (
    <div className="mb-4 space-y-2">
      <button
        ref={trigger}
        type="button"
        className={ACTION_BUTTON_CLASS}
        aria-expanded={draft !== undefined}
        aria-disabled={saving}
        onClick={() => {
          if (saving) return;
          setMessage("");
          if (draft !== undefined) close();
          else setDraft(account.nickname ?? "");
        }}
      >
        <Pencil size={16} aria-hidden />
        {label}
      </button>
      {message && <p role="status">{message}</p>}
      {draft !== undefined && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            void submit(draft);
          }}
        >
          <p className="text-sm text-muted">
            Original name: {account.originalName}
            {account.mask && " · Ends in " + account.mask}
          </p>
          <label className={LABEL_CLASS}>
            Nickname
            <input
              ref={input}
              className={INPUT_CLASS}
              value={draft}
              readOnly={saving}
              placeholder={account.originalName}
              onChange={(event) => setDraft(event.target.value)}
            />
          </label>
          <p className="text-sm text-muted">
            Use up to 100 characters. Leave blank to use the original name.
          </p>
          {error && (
            <p role="alert" className={FIELD_ERROR_CLASS}>
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button className={SAVE_BUTTON_CLASS} disabled={saving}>
              {saving ? "Saving…" : "Save nickname"}
            </button>
            <button
              type="button"
              className={ACTION_BUTTON_CLASS}
              disabled={saving}
              onClick={close}
            >
              Cancel
            </button>
            {account.nickname && (
              <button
                type="button"
                className={ACTION_BUTTON_CLASS}
                disabled={saving}
                onClick={() => void submit("")}
              >
                Remove nickname
              </button>
            )}
          </div>
        </form>
      )}
    </div>
  );
}
