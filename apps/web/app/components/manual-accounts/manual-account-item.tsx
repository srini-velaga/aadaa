"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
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
import type {
  ArchiveManualAccountInput,
  DatedBalanceDraft,
  ManualAccountActionResult,
  ManualAccountRecord,
  RecordDatedBalanceInput,
  RenameManualAccountInput,
} from "./manual-accounts.types";
import {
  formatExactDecimal,
  formatSnapshotDate,
  getAccountTypeLabel,
  isValidDecimalString,
  isZeroDecimalString,
  validateDatedBalance,
  validateRenameAccount,
} from "./manual-accounts.validation";

export type AccountActionPanel = "none" | "rename" | "balance" | "archive";

export interface ManualAccountItemProps {
  account: ManualAccountRecord;
  onRenameAccount?: (
    input: RenameManualAccountInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
  onRecordBalance?: (
    input: RecordDatedBalanceInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
  onArchiveAccount?: (
    input: ArchiveManualAccountInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
  onCancelPanel?: (panel: Exclude<AccountActionPanel, "none">) => void;
  initialPanel?: AccountActionPanel;
  initialRenameDraft?: string;
  initialBalanceDraft?: Partial<DatedBalanceDraft>;
  initialPanelError?: string | null;
  initialHistoryOpen?: boolean;
  initialBusy?: boolean;
  defaultBalanceDate?: string;
}

const INPUT_CLASS =
  "mt-1.5 block w-full rounded-xl border border-[#163e34]/20 bg-white px-3.5 py-2.5 text-sm text-[#163e34] placeholder:text-[#496359]/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:bg-[#f3f2ed] disabled:opacity-65 aria-[invalid=true]:border-[#b9382c] aria-[invalid=true]:bg-[#fff8f7]";

const LABEL_CLASS = "block text-sm font-medium text-[#163e34]";
const ERROR_CLASS = "mt-1.5 text-xs font-medium text-[#8f251b]";

export function ManualAccountItem({
  account,
  onRenameAccount,
  onRecordBalance,
  onArchiveAccount,
  onCancelPanel,
  initialPanel = "none",
  initialRenameDraft,
  initialBalanceDraft,
  initialPanelError = null,
  initialHistoryOpen = false,
  initialBusy = false,
  defaultBalanceDate = "",
}: ManualAccountItemProps) {
  const idPrefix = useId();
  const isArchived = account.archivedAt !== null;

  const [activePanel, setActivePanel] =
    useState<AccountActionPanel>(initialPanel);
  const [historyOpen, setHistoryOpen] = useState(initialHistoryOpen);
  const [renameDraft, setRenameDraft] = useState(
    initialRenameDraft ?? account.name,
  );
  const [balanceDraft, setBalanceDraft] = useState<DatedBalanceDraft>({
    amount: initialBalanceDraft?.amount ?? "",
    asOfDate: initialBalanceDraft?.asOfDate ?? defaultBalanceDate,
    note: initialBalanceDraft?.note ?? "",
  });
  const [panelError, setPanelError] = useState<string | null>(
    initialPanelError,
  );
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(initialBusy);
  const [focusInvalidSeq, setFocusInvalidSeq] = useState(0);

  const renameTriggerRef = useRef<HTMLButtonElement>(null);
  const balanceTriggerRef = useRef<HTMLButtonElement>(null);
  const archiveTriggerRef = useRef<HTMLButtonElement>(null);
  const historyTriggerRef = useRef<HTMLButtonElement>(null);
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
      if (target === "history") historyTriggerRef.current?.focus();
    }
  }, [activePanel]);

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
        asOfDate: defaultBalanceDate,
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
    if (!onRenameAccount) {
      setStatusMessage(`Validated rename to "${validation.value}".`);
      closePanel(true);
      return;
    }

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
        if (result.fieldErrors) setFieldErrors(result.fieldErrors);
        return;
      }
      setStatusMessage(result.message ?? `Renamed to ${validation.value}.`);
      // Do not close or reset if the user switched panels or started a newer draft.
      if (operationIdRef.current === submittedOpId) {
        closePanel(true, "rename", "complete");
      }
    } catch (error) {
      if (!isMountedRef.current || operationIdRef.current !== submittedOpId) {
        return;
      }
      setPanelError(
        error instanceof Error
          ? error.message
          : "Could not rename account. Your input was kept.",
      );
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
    if (!onRecordBalance) {
      setStatusMessage(
        `Validated ${formatExactDecimal(validation.value.amount, validation.value.currency)} on ${validation.value.asOfDate}.`,
      );
      closePanel(true);
      return;
    }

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
        if (result.fieldErrors) setFieldErrors(result.fieldErrors);
        return;
      }
      setStatusMessage(
        result.message ??
          `Recorded ${formatExactDecimal(validation.value.amount, validation.value.currency)} for ${formatSnapshotDate(validation.value.asOfDate)}.`,
      );
      if (operationIdRef.current === submittedOpId) {
        closePanel(true, "balance", "complete");
      }
    } catch (error) {
      if (!isMountedRef.current || operationIdRef.current !== submittedOpId) {
        return;
      }
      setPanelError(
        error instanceof Error
          ? error.message
          : "Could not record balance update. Your entries were kept.",
      );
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

    if (!onArchiveAccount) {
      setStatusMessage(`Archive confirmed for ${account.name}.`);
      closePanel(true, "history");
      return;
    }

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
      setStatusMessage(
        result.message ?? `${account.name} archived. History is retained.`,
      );
      // If the card stays mounted (e.g. All filter), focus the surviving History button.
      if (operationIdRef.current === submittedOpId) {
        closePanel(true, "history", "complete");
      }
    } catch (error) {
      if (!isMountedRef.current || operationIdRef.current !== submittedOpId) {
        return;
      }
      setPanelError(
        error instanceof Error
          ? error.message
          : "Could not archive account. No changes were saved.",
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
    currentBalance !== null && isZeroDecimalString(currentBalance.amount);
  const trimmedDraftAmount = balanceDraft.amount.trim();
  const draftAmountValid =
    trimmedDraftAmount.length > 0 && isValidDecimalString(trimmedDraftAmount);
  const draftAmountZero =
    draftAmountValid && isZeroDecimalString(trimmedDraftAmount);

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
        isArchived
          ? "border-[#163e34]/12 bg-[#f3f2ed]"
          : "border-black/10 bg-white"
      }`}
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                account.classification === "asset"
                  ? "bg-[#e6eee4] text-[#163e34]"
                  : "bg-[#f6ede3] text-[#7a4212]"
              }`}
            >
              {account.classification === "asset" ? "Asset" : "Debt"}
            </span>
            <span className="rounded-full border border-[#163e34]/15 bg-[#fafaf7] px-2.5 py-0.5 text-xs text-[#38544b]">
              {getAccountTypeLabel(account.accountType)}
            </span>
            <span className="rounded-full border border-[#163e34]/15 bg-[#fafaf7] px-2.5 py-0.5 text-xs font-medium tracking-wide text-[#163e34]">
              {account.currency}
            </span>
            {isArchived ? (
              <span className="rounded-full bg-[#e3dfd4] px-2.5 py-0.5 text-xs font-medium text-[#4a4232]">
                Archived · History retained
              </span>
            ) : null}
          </div>

          <h3
            id={headingId}
            className="mt-2.5 font-serif text-2xl tracking-tight text-[#163e34]"
          >
            {account.name}
          </h3>
          {account.institutionName ? (
            <p className="mt-0.5 text-xs text-[#496359]">
              {account.institutionName}
            </p>
          ) : null}
        </div>

        <div className="min-w-0 sm:text-right">
          {currentBalance === null ? (
            <div>
              <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                <span className="text-lg font-medium text-[#496359]">
                  No balance recorded
                </span>
                <span className="rounded-full bg-[#f2ece1] px-2 py-0.5 text-xs font-medium text-[#6d4c21]">
                  Missing
                </span>
              </div>
              <p className="mt-1 text-xs text-[#496359]">
                Not treated as zero until entered
              </p>
            </div>
          ) : (
            <div>
              <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                <span className="text-2xl font-medium tracking-tight text-[#163e34] tabular-nums">
                  {formatExactDecimal(
                    currentBalance.amount,
                    currentBalance.currency,
                  )}
                </span>
                {isZeroBalance ? (
                  <span className="rounded-full bg-[#e6eee4] px-2 py-0.5 text-xs font-medium text-[#163e34]">
                    Zero balance
                  </span>
                ) : null}
              </div>
              <p className="mt-1 text-xs text-[#496359]">
                As of{" "}
                <time dateTime={currentBalance.asOfDate}>
                  {formatSnapshotDate(currentBalance.asOfDate)}
                </time>
                {currentBalance.note ? ` · ${currentBalance.note}` : ""}
              </p>
            </div>
          )}
        </div>
      </div>

      {isArchived && account.archivedAt ? (
        <p className="mt-3 rounded-2xl border border-[#163e34]/10 bg-[#fafaf7] px-3.5 py-2.5 text-xs leading-5 text-[#496359]">
          Archived on{" "}
          <time dateTime={account.archivedAt}>
            {formatSnapshotDate(account.archivedAt)}
          </time>
          . Historical snapshots remain available below and this account is
          excluded from current totals once connected.
        </p>
      ) : null}

      {statusMessage ? (
        <p
          role="status"
          aria-live="polite"
          className="mt-4 rounded-2xl border border-[#346957]/25 bg-[#e7eee3]/70 px-3.5 py-2.5 text-sm text-[#163e34]"
        >
          {statusMessage}
        </p>
      ) : null}

      <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-black/8 pt-4">
        <button
          ref={renameTriggerRef}
          type="button"
          disabled={isArchived || busy}
          aria-expanded={activePanel === "rename"}
          onClick={() =>
            activePanel === "rename" ? closePanel(false) : openPanel("rename")
          }
          className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full border border-[#163e34]/20 bg-white px-3.5 py-1.5 text-xs font-medium text-[#163e34] transition-colors hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Pencil size={14} aria-hidden />
          Rename
        </button>

        <button
          ref={balanceTriggerRef}
          type="button"
          disabled={isArchived || busy}
          aria-expanded={activePanel === "balance"}
          onClick={() =>
            activePanel === "balance" ? closePanel(false) : openPanel("balance")
          }
          className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full border border-[#163e34]/20 bg-white px-3.5 py-1.5 text-xs font-medium text-[#163e34] transition-colors hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-50"
        >
          <CalendarClock size={14} aria-hidden />
          Update balance
        </button>

        <button
          ref={archiveTriggerRef}
          type="button"
          disabled={isArchived || busy}
          aria-expanded={activePanel === "archive"}
          onClick={() =>
            activePanel === "archive" ? closePanel(false) : openPanel("archive")
          }
          className="inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full border border-[#b8681f]/35 bg-white px-3.5 py-1.5 text-xs font-medium text-[#8a4b10] transition-colors hover:bg-[#fff4e6] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#8a4b10] disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Archive size={14} aria-hidden />
          Archive
        </button>

        <button
          ref={historyTriggerRef}
          type="button"
          aria-expanded={historyOpen}
          aria-controls={historyOpen ? historyPanelId : undefined}
          onClick={() => setHistoryOpen((prev) => !prev)}
          className="ml-auto inline-flex min-h-10 cursor-pointer items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium text-[#38544b] transition-colors hover:bg-[#e6eee4]/70 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34]"
        >
          <History size={14} aria-hidden />
          History ({account.balanceHistory.length})
          {historyOpen ? (
            <ChevronUp size={14} aria-hidden />
          ) : (
            <ChevronDown size={14} aria-hidden />
          )}
        </button>
      </div>

      {activePanel === "rename" ? (
        <form
          ref={renameFormRef}
          onSubmit={handleRenameSubmit}
          onKeyDown={handlePanelKeyDown}
          noValidate
          className="mt-4 rounded-2xl border border-[#163e34]/15 bg-[#fafaf7] p-4"
        >
          <h4 className="text-sm font-semibold text-[#163e34]">
            Rename account
          </h4>
          {panelError ? (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-xl border border-[#c94a3d]/50 bg-[#fdf2f0] px-3 py-2 text-xs text-[#8f251b]"
            >
              <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />
              <span>{panelError}</span>
            </div>
          ) : null}
          <fieldset disabled={busy} className="mt-3">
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
              type="submit"
              disabled={busy}
              className="min-h-10 cursor-pointer rounded-full bg-[#163e34] px-4 py-2 text-xs font-medium text-[#fafaf7] hover:bg-[#1f5346] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:opacity-60"
            >
              {busy ? "Saving…" : "Save name"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => closePanel(true)}
              className="min-h-10 cursor-pointer rounded-full border border-[#163e34]/20 bg-white px-4 py-2 text-xs font-medium text-[#163e34] hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:opacity-60"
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
          className="mt-4 rounded-2xl border border-[#163e34]/15 bg-[#fafaf7] p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-[#163e34]">
              Enter dated balance update
            </h4>
            <span className="rounded-full border border-[#163e34]/15 bg-white px-2.5 py-0.5 text-xs font-medium text-[#163e34]">
              Currency: {account.currency}
            </span>
          </div>
          <p className="mt-1 text-xs leading-5 text-[#496359]">
            Earlier daily snapshots are preserved. Sign rules and totals are
            applied by the domain layer.
          </p>

          {panelError ? (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-xl border border-[#c94a3d]/50 bg-[#fdf2f0] px-3 py-2 text-xs text-[#8f251b]"
            >
              <AlertCircle size={15} className="mt-0.5 shrink-0" aria-hidden />
              <span>{panelError}</span>
            </div>
          ) : null}

          <fieldset disabled={busy} className="mt-3 space-y-3">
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
                  inputMode="decimal"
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
                  <p className="mt-1 text-xs text-[#38544b] tabular-nums">
                    Preview:{" "}
                    {formatExactDecimal(trimmedDraftAmount, account.currency)}
                    {draftAmountZero ? " (explicit zero)" : ""}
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
              <label htmlFor={balanceNoteId} className={LABEL_CLASS}>
                Note{" "}
                <span className="font-normal text-[#496359]">(optional)</span>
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
              type="submit"
              disabled={busy}
              className="min-h-10 cursor-pointer rounded-full bg-[#163e34] px-4 py-2 text-xs font-medium text-[#fafaf7] hover:bg-[#1f5346] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:opacity-60"
            >
              {busy ? "Saving…" : "Save balance update"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => closePanel(true)}
              className="min-h-10 cursor-pointer rounded-full border border-[#163e34]/20 bg-white px-4 py-2 text-xs font-medium text-[#163e34] hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:opacity-60"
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
          className="mt-4 rounded-2xl border border-[#b8681f]/40 bg-[#fff8ef] p-4"
        >
          <h4
            id={archiveTitleId}
            className="text-sm font-semibold text-[#7a4212]"
          >
            Archive {account.name}?
          </h4>
          <p
            id={archiveDescId}
            className="mt-1.5 text-xs leading-5 text-[#5c3615]"
          >
            History is retained. Archiving removes this account from current
            totals once connected, while keeping all dated balance snapshots
            intact for audit and review.
          </p>

          {panelError ? (
            <div
              role="alert"
              className="mt-3 flex items-start gap-2 rounded-xl border border-[#c94a3d]/50 bg-[#fdf2f0] px-3 py-2 text-xs text-[#8f251b]"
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
              className="min-h-10 cursor-pointer rounded-full border border-[#163e34]/25 bg-white px-4 py-2 text-xs font-medium text-[#163e34] hover:bg-[#e6eee4] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:opacity-60"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleArchiveConfirm}
              className="min-h-10 cursor-pointer rounded-full bg-[#8a4b10] px-4 py-2 text-xs font-medium text-white hover:bg-[#703b0a] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#8a4b10] disabled:opacity-60"
            >
              {busy ? "Archiving…" : "Confirm archive"}
            </button>
          </div>
        </div>
      ) : null}

      {historyOpen ? (
        <div
          id={historyPanelId}
          className="mt-4 rounded-2xl border border-[#163e34]/10 bg-[#fafaf7] p-4"
        >
          <p className="text-xs font-medium text-[#38544b]">
            Dated balance snapshots — earlier entries are preserved when
            corrections are added.
          </p>
          {account.balanceHistory.length === 0 ? (
            <p className="mt-2.5 text-xs text-[#496359]">
              No snapshots recorded yet. Current balance is missing, not zero.
            </p>
          ) : (
            <ul className="mt-3 divide-y divide-black/8">
              {account.balanceHistory.map((snapshot, index) => (
                <li
                  key={`${snapshot.asOfDate}-${snapshot.amount}-${index}`}
                  className="flex flex-col gap-1 py-2.5 text-sm sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <time
                      dateTime={snapshot.asOfDate}
                      className="font-medium text-[#163e34] tabular-nums"
                    >
                      {formatSnapshotDate(snapshot.asOfDate)}
                    </time>
                    {snapshot.note ? (
                      <p className="text-xs text-[#496359]">{snapshot.note}</p>
                    ) : null}
                  </div>
                  <div className="flex items-center gap-2 sm:justify-end">
                    <span className="font-medium text-[#163e34] tabular-nums">
                      {formatExactDecimal(snapshot.amount, snapshot.currency)}
                    </span>
                    {isZeroDecimalString(snapshot.amount) ? (
                      <span className="rounded-full bg-[#e6eee4] px-2 py-0.5 text-[11px] font-medium text-[#163e34]">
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
