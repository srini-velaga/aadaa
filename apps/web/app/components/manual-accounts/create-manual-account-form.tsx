"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { AlertCircle, CheckCircle2, Plus } from "lucide-react";
import type {
  AccountClassification,
  CreateManualAccountDraft,
  CreateManualAccountInput,
  ManualAccountActionResult,
  ManualAccountType,
} from "./manual-accounts.types";
import {
  SUPPORTED_CURRENCY_OPTIONS,
  formatExactDecimal,
  getAccountTypeOptions,
  isValidCurrencyCode,
  isValidDecimalString,
  isZeroDecimalString,
  validateCreateAccount,
} from "./manual-accounts.validation";

export const EMPTY_CREATE_DRAFT: CreateManualAccountDraft = {
  name: "",
  classification: "asset",
  accountType: "checking",
  currency: "",
  institutionName: "",
  openingBalanceAmount: "",
  openingBalanceDate: "",
  openingBalanceNote: "",
};

export interface CreateManualAccountFormProps {
  onCreateAccount?: (
    input: CreateManualAccountInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
  initialDraft?: Partial<CreateManualAccountDraft>;
  initialError?: string | null;
  initialFieldErrors?: Record<string, string>;
  initialBusy?: boolean;
}

const INPUT_CLASS =
  "mt-1.5 block w-full rounded-xl border border-[#163e34]/20 bg-white px-3.5 py-2.5 text-sm text-[#163e34] placeholder:text-[#496359]/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:bg-[#f3f2ed] disabled:opacity-65 aria-[invalid=true]:border-[#b9382c] aria-[invalid=true]:bg-[#fff8f7]";

const LABEL_CLASS = "block text-sm font-medium text-[#163e34]";
const HINT_CLASS = "mt-1 text-xs leading-5 text-[#496359]";
const ERROR_CLASS = "mt-1.5 text-xs font-medium text-[#8f251b]";

function buildDescribedBy(
  ...ids: (string | undefined | false)[]
): string | undefined {
  const active = ids.filter(Boolean);
  return active.length > 0 ? active.join(" ") : undefined;
}

export function CreateManualAccountForm({
  onCreateAccount,
  initialDraft,
  initialError = null,
  initialFieldErrors = {},
  initialBusy = false,
}: CreateManualAccountFormProps) {
  const idPrefix = useId();
  const [draft, setDraft] = useState<CreateManualAccountDraft>({
    ...EMPTY_CREATE_DRAFT,
    ...initialDraft,
  });
  const [fieldErrors, setFieldErrors] =
    useState<Record<string, string>>(initialFieldErrors);
  const [formError, setFormError] = useState<string | null>(initialError);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(initialBusy);
  const [focusInvalidSeq, setFocusInvalidSeq] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);
  const draftRef = useRef(draft);
  const isMountedRef = useRef(true);
  const submitSeqRef = useRef(0);
  const submittingRef = useRef(false);

  useEffect(() => {
    draftRef.current = draft;
  }, [draft]);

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
    setDraft((prev) => ({ ...prev, [key]: value }));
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
    const keepType = allowed.some((opt) => opt.value === draft.accountType);
    setDraft((prev) => ({
      ...prev,
      classification,
      accountType: keepType ? prev.accountType : allowed[0].value,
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
    if (!onCreateAccount) {
      setStatusMessage(
        `Validated ${validation.value.name} (${validation.value.currency}) — no callback connected.`,
      );
      return;
    }

    const submittedSeq = ++submitSeqRef.current;
    const submittedDraft = draft;
    submittingRef.current = true;
    setBusy(true);
    try {
      const result = await onCreateAccount(validation.value);
      if (!isMountedRef.current) return;
      if (!result.ok) {
        if (submitSeqRef.current !== submittedSeq) return;
        setFormError(result.error);
        if (result.fieldErrors) {
          setFieldErrors(result.fieldErrors);
        }
        return;
      }

      // Guard against clearing a newer draft if state changed while the save was pending.
      if (
        submitSeqRef.current === submittedSeq &&
        draftRef.current === submittedDraft
      ) {
        setDraft({ ...EMPTY_CREATE_DRAFT });
        setFieldErrors({});
        setFormError(null);
      }
      setStatusMessage(
        result.message ??
          `Added ${validation.value.name} (${validation.value.currency}).`,
      );
    } catch (error) {
      if (!isMountedRef.current || submitSeqRef.current !== submittedSeq) {
        return;
      }
      setFormError(
        error instanceof Error
          ? error.message
          : "Could not save this account. Your entries were kept.",
      );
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
      aria-labelledby={`${idPrefix}-heading`}
      className="min-w-0 rounded-3xl border border-[#163e34]/12 bg-[#e7eee3] p-6 [overflow-wrap:anywhere] sm:p-7"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2
            id={`${idPrefix}-heading`}
            className="font-serif text-2xl tracking-tight text-[#163e34] sm:text-3xl"
          >
            Add manual account
          </h2>
          <p className="mt-1.5 text-sm leading-6 text-[#38544b]">
            Record an asset or debt with an explicit currency. Leave opening
            balance blank to mark it missing instead of zero.
          </p>
        </div>
      </div>

      {formError ? (
        <div
          role="alert"
          className="mt-5 flex items-start gap-2.5 rounded-2xl border border-[#c94a3d]/50 bg-[#fdf2f0] px-4 py-3 text-sm text-[#8f251b]"
        >
          <AlertCircle size={17} className="mt-0.5 shrink-0" aria-hidden />
          <span>{formError}</span>
        </div>
      ) : null}

      {statusMessage ? (
        <div
          role="status"
          aria-live="polite"
          className="mt-5 flex items-start gap-2.5 rounded-2xl border border-[#346957]/30 bg-white px-4 py-3 text-sm text-[#163e34]"
        >
          <CheckCircle2
            size={17}
            className="mt-0.5 shrink-0 text-[#346957]"
            aria-hidden
          />
          <span>{statusMessage}</span>
        </div>
      ) : null}

      <form
        ref={formRef}
        onSubmit={handleSubmit}
        noValidate
        className="mt-6 space-y-5"
      >
        <fieldset disabled={busy} className="space-y-5">
          <fieldset>
            <legend className={LABEL_CLASS}>Classification</legend>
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
                    className={`flex cursor-pointer flex-col rounded-2xl border px-3.5 py-2.5 transition-colors has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-[#163e34] ${
                      selected
                        ? "border-[#163e34] bg-[#163e34] text-[#fafaf7]"
                        : "border-[#163e34]/20 bg-white text-[#163e34] hover:bg-[#f4f7f2]"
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
                    <span className="text-sm font-medium">{option.label}</span>
                    <span
                      className={`mt-0.5 text-xs ${
                        selected ? "text-[#e6eee4]" : "text-[#496359]"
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
              <span className="text-[#8f251b]" aria-hidden="true">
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
                <span className="text-[#8f251b]" aria-hidden="true">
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
                  <option key={currency.code} value={currency.code}>
                    {currency.label}
                  </option>
                ))}
              </select>
              <p id={currencyHintId} className={HINT_CLASS}>
                Always explicit; no default currency is assumed.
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
              <span className="font-normal text-[#496359]">(optional)</span>
            </label>
            <input
              id={institutionId}
              type="text"
              value={draft.institutionName}
              onChange={(event) =>
                updateField("institutionName", event.target.value)
              }
              placeholder="e.g. Pinecrest Credit Union (synthetic)"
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

          <div className="rounded-2xl border border-[#163e34]/12 bg-white/80 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-[#163e34]">
                Opening balance{" "}
                <span className="font-normal text-[#496359]">(optional)</span>
              </h3>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  trimmedAmount === ""
                    ? "bg-[#f2ece1] text-[#6d4c21]"
                    : previewIsZero
                      ? "bg-[#e6eee4] text-[#163e34]"
                      : hasValidPreviewAmount
                        ? "bg-[#163e34]/10 text-[#163e34]"
                        : "bg-[#fdf2f0] text-[#8f251b]"
                }`}
              >
                {trimmedAmount === ""
                  ? "Will save as missing"
                  : previewIsZero
                    ? "Explicit zero balance"
                    : hasValidPreviewAmount
                      ? isValidCurrencyCode(trimmedCurrency)
                        ? formatExactDecimal(trimmedAmount, trimmedCurrency)
                        : `${trimmedAmount} (pick currency)`
                      : "Check decimal format"}
              </span>
            </div>

            <div className="mt-3 space-y-3.5">
              <div>
                <label htmlFor={amountId} className={LABEL_CLASS}>
                  Amount (decimal string)
                </label>
                <input
                  id={amountId}
                  type="text"
                  inputMode="decimal"
                  value={draft.openingBalanceAmount}
                  onChange={(event) =>
                    updateField("openingBalanceAmount", event.target.value)
                  }
                  placeholder="Blank = missing, 0.00 = zero"
                  aria-invalid={Boolean(fieldErrors.openingBalanceAmount)}
                  aria-describedby={buildDescribedBy(
                    amountHintId,
                    fieldErrors.openingBalanceAmount && amountErrorId,
                  )}
                  autoComplete="off"
                  className={`${INPUT_CLASS} tabular-nums`}
                />
                <p id={amountHintId} className={HINT_CLASS}>
                  Digits and optional decimal point only. Leave blank if
                  unknown.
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
                Snapshot note{" "}
                <span className="font-normal text-[#496359]">(optional)</span>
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

            <p className="mt-3 text-xs leading-5 text-[#496359]">
              Amounts are kept as exact decimal strings without sign conversion.
              Sign rules and totals are handled by the domain layer.
            </p>
          </div>
        </fieldset>

        <button
          type="submit"
          disabled={busy}
          className="flex min-h-11 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-[#163e34] px-5 py-2.5 text-sm font-medium text-[#fafaf7] transition-colors hover:bg-[#1f5346] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Plus size={16} aria-hidden />
          {busy ? "Saving account…" : "Add manual account"}
        </button>
      </form>
    </section>
  );
}
