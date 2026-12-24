"use client";

import {
  useEffect,
  useId,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { AlertCircle, CheckCircle2, Plus } from "lucide-react";
import { balanceLabel } from "../accounts/balance-label";
import { BalanceGuidance, creditConfirmed } from "./balance-guidance";
import type {
  AccountClassification,
  CreateManualAccountDraft,
  ManualAccountCallbacks,
  ManualAccountType,
} from "./manual-accounts.types";
import {
  SUPPORTED_CURRENCY_OPTIONS,
  today,
  getAccountTypeOptions,
  isValidCurrencyCode,
  isValidDecimalString,
  isZeroDecimalString,
  validateCreateAccount,
} from "./manual-accounts.validation";

const EMPTY_CREATE_DRAFT: CreateManualAccountDraft = {
  name: "",
  classification: "asset",
  accountType: "checking",
  currency: "",
  institutionName: "",
  openingBalanceAmount: "",
  openingBalanceDate: "",
  openingBalanceNote: "",
};

interface CreateManualAccountFormProps {
  onCreateAccount: ManualAccountCallbacks["onCreateAccount"];
}

const INPUT_CLASS =
  "mt-1.5 block min-h-11 min-w-0 w-full rounded-xl border border-muted bg-white px-3.5 py-2.5 text-sm text-ink placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-soft disabled:text-ink/65 aria-[invalid=true]:border-error aria-[invalid=true]:bg-danger";

const LABEL_CLASS = "block text-sm font-medium text-ink";
const HINT_CLASS = "mt-1 text-xs leading-5 text-muted";
const ERROR_CLASS = "mt-1.5 text-xs font-medium text-error";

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
  const submitRef = useRef<HTMLButtonElement>(null);
  const wasBusyRef = useRef(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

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
  const trimmedCurrency = draft.currency.trim();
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
      setStatusMessage(result.message);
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
      id="add-account"
      aria-labelledby={`${idPrefix}-heading`}
      className="min-w-0 rounded-3xl border border-ink/12 bg-soft p-6 [overflow-wrap:anywhere] sm:p-7"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2
            id={`${idPrefix}-heading`}
            className="font-semibold text-2xl tracking-tight text-ink sm:text-3xl"
          >
            Add manual account
          </h2>
          <p className="mt-1.5 text-sm leading-6 text-muted">
            Add something you own or owe. Leave the balance blank if you
            don&apos;t know it.
          </p>
        </div>
      </div>

      <form
        ref={formRef}
        onSubmit={handleSubmit}
        noValidate
        className="mt-6 space-y-5"
      >
        <fieldset disabled={busy} className="min-w-0 space-y-5">
          <fieldset>
            <legend className={LABEL_CLASS}>Asset or debt</legend>
            <div className="mt-2 grid grid-cols-2 gap-2.5">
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
                      onChange={() => handleClassificationChange(option.value)}
                      className="sr-only"
                    />
                    <span className="text-sm font-medium">
                      {option.label}
                      {selected && <span aria-hidden> ✓</span>}
                    </span>
                    <span
                      className={`mt-0.5 text-xs ${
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
              <p role="alert" className={ERROR_CLASS}>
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
              <p id={nameErrorId} role="alert" className={ERROR_CLASS}>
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
                <p id={typeErrorId} role="alert" className={ERROR_CLASS}>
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
                <option value="">Select currency…</option>
                {SUPPORTED_CURRENCY_OPTIONS.map((currency) => (
                  <option key={currency} value={currency}>
                    {currency}
                  </option>
                ))}
              </select>
              <p id={currencyHintId} className={HINT_CLASS}>
                Choose the currency used on your statement.
              </p>
              {fieldErrors.currency ? (
                <p id={currencyErrorId} role="alert" className={ERROR_CLASS}>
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
              <p id={institutionErrorId} role="alert" className={ERROR_CLASS}>
                {fieldErrors.institutionName}
              </p>
            ) : null}
          </div>

          <div className="rounded-2xl border border-ink/12 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-ink">
                Opening balance{" "}
                <span className="font-normal text-muted">(optional)</span>
              </h3>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  trimmedAmount === ""
                    ? "bg-ivory text-warning"
                    : previewIsZero
                      ? "bg-mint text-ink"
                      : hasValidPreviewAmount
                        ? "bg-soft text-ink"
                        : "bg-danger text-error"
                }`}
              >
                {trimmedAmount === ""
                  ? "No balance yet"
                  : previewIsZero
                    ? "Zero balance"
                    : hasValidPreviewAmount
                      ? isValidCurrencyCode(trimmedCurrency)
                        ? balanceLabel(draft.accountType, {
                            amount: trimmedAmount,
                            currency: trimmedCurrency,
                          })
                        : `${trimmedAmount} (pick currency)`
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
                  <p id={amountErrorId} role="alert" className={ERROR_CLASS}>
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
                  <p id={dateErrorId} role="alert" className={ERROR_CLASS}>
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
                <p id={noteErrorId} role="alert" className={ERROR_CLASS}>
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
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-2xl border border-error bg-danger px-4 py-3 text-sm text-error"
          >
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

        <button
          ref={submitRef}
          type="submit"
          disabled={busy}
          className="flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
        >
          <Plus size={16} aria-hidden />
          {busy ? "Saving account…" : "Add manual account"}
        </button>
      </form>
    </section>
  );
}
