"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
  type ReactNode,
} from "react";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import { balanceLabel } from "../accounts/balance-label";
import { exactMoney } from "../overview/format";
import {
  ERROR_BOX_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  TILE_CLASS,
} from "../transactions/transactions.styles";
import { BalanceGuidance, creditConfirmed } from "./balance-guidance";
import {
  ACTION_BUTTON_CLASS,
  FIELD_ERROR_CLASS,
  HINT_CLASS,
  SAVE_BUTTON_CLASS,
} from "./styles";
import type {
  AccountClassification,
  CreateManualAccountDraft,
  ManualAccountCallbacks,
  ManualAccountSaved,
  ManualAccountType,
} from "./manual-accounts.types";
import {
  SUPPORTED_CURRENCY_OPTIONS,
  today,
  getAccountTypeOptions,
  isValidDecimalString,
  isZeroDecimalString,
  validateCreateAccount,
} from "./manual-accounts.validation";

const EMPTY_CREATE_DRAFT: CreateManualAccountDraft = {
  name: "",
  classification: "asset",
  accountType: "checking",
  currency: "USD",
  institutionName: "",
  openingBalanceAmount: "",
  openingBalanceDate: "",
  openingBalanceNote: "",
};

interface CreateManualAccountFormProps {
  onCreateAccount: ManualAccountCallbacks["onCreateAccount"];
  /** Where a button opens and closes it. What was typed stays in between. */
  open?: boolean;
  onClose?: () => void;
  /** What happens after a save, where the form does not say it itself. */
  onSaved?: (saved: ManualAccountSaved) => void;
  title?: string;
  intro?: string;
  submit?: string;
  /** Stands above the title. */
  back?: ReactNode;
  /** Stands above the fields. */
  children?: ReactNode;
  /** Takes the place of the fields. What was typed in them stays. */
  instead?: ReactNode;
}

function buildDescribedBy(
  ...ids: (string | undefined | false)[]
): string | undefined {
  const active = ids.filter(Boolean);
  return active.length > 0 ? active.join(" ") : undefined;
}

// The static preview has no browser calendar until hydration.
const subscribe = () => () => {};

export function CreateManualAccountForm({
  onCreateAccount,
  open = true,
  onClose,
  onSaved,
  title = "Add an account",
  intro = "Add something you own or owe. Leave the balance blank if you don’t know it.",
  submit = "Save account",
  back,
  children,
  instead,
}: CreateManualAccountFormProps) {
  const idPrefix = useId();
  const localDay = useSyncExternalStore(subscribe, today, () => "");
  const [edits, setEdits] = useState<Partial<CreateManualAccountDraft>>({});
  const draft = {
    ...EMPTY_CREATE_DRAFT,
    openingBalanceDate: localDay,
    ...edits,
  };
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [focusInvalidSeq, setFocusInvalidSeq] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);
  const isMountedRef = useRef(true);
  const submittingRef = useRef(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const submitRef = useRef<HTMLButtonElement>(null);
  const wasBusyRef = useRef(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  const opened = open && onClose !== undefined;
  useEffect(() => {
    if (opened) headingRef.current?.focus();
  }, [opened]);

  useEffect(() => {
    if (focusInvalidSeq === 0) return;
    formRef.current
      ?.querySelector<HTMLElement>('[aria-invalid="true"]')
      ?.focus();
  }, [focusInvalidSeq]);

  useEffect(() => {
    // Saving disables the focused control, and some browsers then drop focus.
    if (wasBusyRef.current && !busy && document.activeElement === document.body)
      submitRef.current?.focus();
    wasBusyRef.current = busy;
  }, [busy]);

  const typeOptions = getAccountTypeOptions(draft.classification);
  const trimmedAmount = draft.openingBalanceAmount.trim();
  const hasValidPreviewAmount =
    trimmedAmount.length > 0 && isValidDecimalString(trimmedAmount);
  const previewIsZero =
    hasValidPreviewAmount && isZeroDecimalString(trimmedAmount);

  function updateField<K extends keyof CreateManualAccountDraft>(
    key: K,
    value: CreateManualAccountDraft[K],
  ) {
    if (busy || submittingRef.current) return;
    setEdits((prev) => ({ ...prev, [key]: value }));
    setFieldErrors((prev) => {
      if (!(key in prev)) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
    setStatusMessage(null);
  }

  function handleClassificationChange(classification: AccountClassification) {
    if (busy || submittingRef.current) return;
    const allowed = getAccountTypeOptions(classification);
    setEdits((prev) => ({
      ...prev,
      classification,
      accountType: allowed[0].value,
    }));
    setFieldErrors((prev) => {
      const next = { ...prev };
      delete next.classification;
      delete next.accountType;
      return next;
    });
    setStatusMessage(null);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || submittingRef.current) return;

    setFormError(null);
    setStatusMessage(null);

    const validation = validateCreateAccount(draft);
    if (!validation.ok) {
      setFieldErrors(validation.errors);
      setFocusInvalidSeq((prev) => prev + 1);
      setFormError("Please fix the highlighted fields and try again.");
      return;
    }

    setFieldErrors({});
    if (
      !creditConfirmed(
        event.currentTarget,
        draft.accountType,
        validation.value.openingBalance?.amount,
      )
    )
      return;

    submittingRef.current = true;
    setBusy(true);
    try {
      const result = await onCreateAccount(validation.value);
      if (!isMountedRef.current) return;
      if (!result.ok) {
        setFormError(result.error);
        if (result.fieldErrors) {
          setFieldErrors(result.fieldErrors);
          setFocusInvalidSeq((prev) => prev + 1);
        }
        return;
      }

      setEdits({});
      if (onSaved) onSaved(result);
      else setStatusMessage(result.message);
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") return;
      if (!isMountedRef.current) {
        return;
      }
      setFormError("Could not save this account. Your entries were kept.");
    } finally {
      submittingRef.current = false;
      if (isMountedRef.current) {
        setBusy(false);
      }
    }
  }

  const nameId = `${idPrefix}-name`;
  const nameErrorId = `${idPrefix}-name-error`;
  const typeId = `${idPrefix}-type`;
  const typeErrorId = `${idPrefix}-type-error`;
  const currencyId = `${idPrefix}-currency`;
  const currencyHintId = `${idPrefix}-currency-hint`;
  const currencyErrorId = `${idPrefix}-currency-error`;
  const institutionId = `${idPrefix}-institution`;
  const institutionErrorId = `${idPrefix}-institution-error`;
  const amountId = `${idPrefix}-amount`;
  const amountHintId = `${idPrefix}-amount-hint`;
  const amountErrorId = `${idPrefix}-amount-error`;
  const dateId = `${idPrefix}-date`;
  const dateErrorId = `${idPrefix}-date-error`;
  const noteId = `${idPrefix}-note`;
  const noteErrorId = `${idPrefix}-note-error`;

  return (
    <section
      hidden={!open}
      aria-labelledby={`${idPrefix}-heading`}
      className={`${TILE_CLASS} min-w-0 [overflow-wrap:anywhere]`}
    >
      {back}
      <h2
        id={`${idPrefix}-heading`}
        ref={headingRef}
        tabIndex={-1}
        className="w-fit rounded-lg text-xl font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
      >
        {title}
      </h2>
      <p className="mt-1.5 max-w-prose leading-7 text-muted">{intro}</p>
      {children}
      {instead}

      <form
        hidden={!!instead}
        ref={formRef}
        onSubmit={handleSubmit}
        noValidate
        className="@container mt-5 space-y-5"
      >
        <fieldset
          disabled={busy}
          className="grid min-w-0 grid-cols-1 items-start gap-5 @3xl:grid-cols-2 @3xl:gap-8"
        >
          <div className="min-w-0 space-y-5">
            <fieldset>
              <legend className={LABEL_CLASS}>Asset or debt</legend>
              <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,8rem),1fr))] gap-2.5">
                {(
                  [
                    {
                      value: "asset",
                      label: "Asset",
                      hint: "Cash, bank, or investment",
                    },
                    {
                      value: "debt",
                      label: "Debt",
                      hint: "Card, loan, or mortgage",
                    },
                  ] as const
                ).map((option) => {
                  const selected = draft.classification === option.value;
                  const radioId = `${idPrefix}-class-${option.value}`;
                  return (
                    <label
                      key={option.value}
                      htmlFor={radioId}
                      className={`flex cursor-pointer flex-col rounded-2xl border px-3.5 py-2.5 transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ink ${
                        selected
                          ? "border-ink bg-action text-ivory"
                          : "border-muted bg-white text-ink hover:bg-soft"
                      }`}
                    >
                      <input
                        id={radioId}
                        type="radio"
                        name={`${idPrefix}-classification`}
                        value={option.value}
                        checked={selected}
                        onChange={() =>
                          handleClassificationChange(option.value)
                        }
                        className="sr-only"
                      />
                      <span className="text-sm font-medium">
                        {option.label}
                        {selected && <span aria-hidden> ✓</span>}
                      </span>
                      <span
                        className={`mt-0.5 text-sm ${
                          selected ? "text-ivory" : "text-muted"
                        }`}
                      >
                        {option.hint}
                      </span>
                    </label>
                  );
                })}
              </div>
              {fieldErrors.classification ? (
                <p role="alert" className={FIELD_ERROR_CLASS}>
                  {fieldErrors.classification}
                </p>
              ) : null}
            </fieldset>

            <div>
              <label htmlFor={nameId} className={LABEL_CLASS}>
                Account name{" "}
                <span className="text-error" aria-hidden="true">
                  *
                </span>
              </label>
              <input
                id={nameId}
                required
                type="text"
                value={draft.name}
                onChange={(event) => updateField("name", event.target.value)}
                placeholder={
                  draft.classification === "asset"
                    ? "e.g. Pinecrest Checking"
                    : "e.g. Harbor Rewards Card"
                }
                aria-invalid={Boolean(fieldErrors.name)}
                aria-describedby={buildDescribedBy(
                  fieldErrors.name && nameErrorId,
                )}
                autoComplete="off"
                className={INPUT_CLASS}
              />
              {fieldErrors.name ? (
                <p id={nameErrorId} role="alert" className={FIELD_ERROR_CLASS}>
                  {fieldErrors.name}
                </p>
              ) : null}
            </div>

            <div className="space-y-4">
              <div>
                <label htmlFor={typeId} className={LABEL_CLASS}>
                  Account type
                </label>
                <select
                  id={typeId}
                  value={draft.accountType}
                  onChange={(event) =>
                    updateField(
                      "accountType",
                      event.target.value as ManualAccountType,
                    )
                  }
                  aria-invalid={Boolean(fieldErrors.accountType)}
                  aria-describedby={buildDescribedBy(
                    fieldErrors.accountType && typeErrorId,
                  )}
                  className={INPUT_CLASS}
                >
                  {typeOptions.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                {fieldErrors.accountType ? (
                  <p
                    id={typeErrorId}
                    role="alert"
                    className={FIELD_ERROR_CLASS}
                  >
                    {fieldErrors.accountType}
                  </p>
                ) : null}
              </div>

              <div>
                <label htmlFor={currencyId} className={LABEL_CLASS}>
                  Currency{" "}
                  <span className="text-error" aria-hidden="true">
                    *
                  </span>
                </label>
                <select
                  id={currencyId}
                  required
                  value={draft.currency}
                  onChange={(event) =>
                    updateField("currency", event.target.value)
                  }
                  aria-invalid={Boolean(fieldErrors.currency)}
                  aria-describedby={buildDescribedBy(
                    currencyHintId,
                    fieldErrors.currency && currencyErrorId,
                  )}
                  className={INPUT_CLASS}
                >
                  {SUPPORTED_CURRENCY_OPTIONS.map((currency) => (
                    <option key={currency} value={currency}>
                      {currency}
                    </option>
                  ))}
                </select>
                <p id={currencyHintId} className={HINT_CLASS}>
                  Change this if your statement uses another currency.
                </p>
                {fieldErrors.currency ? (
                  <p
                    id={currencyErrorId}
                    role="alert"
                    className={FIELD_ERROR_CLASS}
                  >
                    {fieldErrors.currency}
                  </p>
                ) : null}
              </div>
            </div>

            <div>
              <label htmlFor={institutionId} className={LABEL_CLASS}>
                Institution or label{" "}
                <span className="font-normal text-muted">(optional)</span>
              </label>
              <input
                id={institutionId}
                type="text"
                value={draft.institutionName}
                onChange={(event) =>
                  updateField("institutionName", event.target.value)
                }
                placeholder="e.g. Pinecrest Credit Union"
                aria-invalid={Boolean(fieldErrors.institutionName)}
                aria-describedby={buildDescribedBy(
                  fieldErrors.institutionName && institutionErrorId,
                )}
                autoComplete="off"
                className={INPUT_CLASS}
              />
              {fieldErrors.institutionName ? (
                <p
                  id={institutionErrorId}
                  role="alert"
                  className={FIELD_ERROR_CLASS}
                >
                  {fieldErrors.institutionName}
                </p>
              ) : null}
            </div>
          </div>
          <div className="min-w-0 rounded-2xl bg-page p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-bold">
                Opening balance{" "}
                <span className="font-normal text-muted">(optional)</span>
              </h3>
              <span
                className={`rounded-full px-3 py-1 text-sm font-medium ${
                  trimmedAmount === ""
                    ? "border border-warning bg-caution text-warning"
                    : previewIsZero
                      ? "bg-mint text-ink"
                      : hasValidPreviewAmount
                        ? "bg-white text-ink"
                        : "bg-danger text-error"
                }`}
              >
                {trimmedAmount === ""
                  ? "No balance yet"
                  : previewIsZero
                    ? "Zero balance"
                    : hasValidPreviewAmount
                      ? balanceLabel(
                          draft.accountType,
                          {
                            amount: trimmedAmount,
                            currency: draft.currency,
                          },
                          exactMoney,
                        )
                      : "Check decimal format"}
              </span>
            </div>

            <div className="mt-3 space-y-3.5">
              <div>
                <label htmlFor={amountId} className={LABEL_CLASS}>
                  Amount
                </label>
                <input
                  id={amountId}
                  type="text"
                  value={draft.openingBalanceAmount}
                  onChange={(event) =>
                    updateField("openingBalanceAmount", event.target.value)
                  }
                  placeholder="e.g. 1250.50"
                  aria-invalid={Boolean(fieldErrors.openingBalanceAmount)}
                  aria-describedby={buildDescribedBy(
                    amountHintId,
                    fieldErrors.openingBalanceAmount && amountErrorId,
                  )}
                  autoComplete="off"
                  className={`${INPUT_CLASS} tabular-nums`}
                />
                <p id={amountHintId} className={HINT_CLASS}>
                  Leave blank if you don&apos;t know it.
                </p>
                {fieldErrors.openingBalanceAmount ? (
                  <p
                    id={amountErrorId}
                    role="alert"
                    className={FIELD_ERROR_CLASS}
                  >
                    {fieldErrors.openingBalanceAmount}
                  </p>
                ) : null}
              </div>

              <div>
                <label htmlFor={dateId} className={LABEL_CLASS}>
                  As-of date
                </label>
                <input
                  id={dateId}
                  type="date"
                  max={localDay}
                  value={draft.openingBalanceDate}
                  onChange={(event) =>
                    updateField("openingBalanceDate", event.target.value)
                  }
                  aria-invalid={Boolean(fieldErrors.openingBalanceDate)}
                  aria-describedby={buildDescribedBy(
                    fieldErrors.openingBalanceDate && dateErrorId,
                  )}
                  className={`${INPUT_CLASS} tabular-nums`}
                />
                {fieldErrors.openingBalanceDate ? (
                  <p
                    id={dateErrorId}
                    role="alert"
                    className={FIELD_ERROR_CLASS}
                  >
                    {fieldErrors.openingBalanceDate}
                  </p>
                ) : null}
              </div>
            </div>

            <div className="mt-3.5">
              <label htmlFor={noteId} className={LABEL_CLASS}>
                Note <span className="font-normal text-muted">(optional)</span>
              </label>
              <input
                id={noteId}
                type="text"
                value={draft.openingBalanceNote}
                onChange={(event) =>
                  updateField("openingBalanceNote", event.target.value)
                }
                placeholder="e.g. Opening manual statement"
                aria-invalid={Boolean(fieldErrors.openingBalanceNote)}
                aria-describedby={buildDescribedBy(
                  fieldErrors.openingBalanceNote && noteErrorId,
                )}
                autoComplete="off"
                className={INPUT_CLASS}
              />
              {fieldErrors.openingBalanceNote ? (
                <p id={noteErrorId} role="alert" className={FIELD_ERROR_CLASS}>
                  {fieldErrors.openingBalanceNote}
                </p>
              ) : null}
            </div>

            <div className="mt-3 text-sm leading-5 text-muted">
              <BalanceGuidance
                kind={draft.accountType}
                name={draft.name}
                amount={draft.openingBalanceAmount}
                currency={draft.currency}
              />
            </div>
          </div>
        </fieldset>

        {formError ? (
          <div role="alert" className={ERROR_BOX_CLASS}>
            <AlertCircle size={17} className="mt-0.5 shrink-0" aria-hidden />
            <span>{formError}</span>
          </div>
        ) : null}

        {statusMessage ? (
          <div
            role="status"
            aria-live="polite"
            className="flex items-start gap-2.5 rounded-2xl border border-action bg-white px-4 py-3 text-sm text-ink"
          >
            <CheckCircle2
              size={17}
              className="mt-0.5 shrink-0 text-action"
              aria-hidden
            />
            <span>{statusMessage}</span>
          </div>
        ) : null}

        <div className="flex flex-wrap gap-2">
          <button
            ref={submitRef}
            type="submit"
            disabled={busy}
            className={SAVE_BUTTON_CLASS}
          >
            {busy ? "Saving account…" : submit}
          </button>
          {onClose && (
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className={ACTION_BUTTON_CLASS}
            >
              Cancel
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
