import type {
  AccountClassification,
  CreateManualAccountDraft,
  CreateManualAccountInput,
  DatedBalanceDraft,
  ManualAccountType,
  EnteredBalance,
} from "./manual-accounts.types";

interface AccountTypeOption {
  value: ManualAccountType;
  label: string;
  classification: AccountClassification;
}

const ACCOUNT_TYPE_OPTIONS: readonly AccountTypeOption[] = [
  { value: "checking", label: "Checking", classification: "asset" },
  { value: "savings", label: "Savings", classification: "asset" },
  { value: "cash", label: "Cash", classification: "asset" },
  { value: "investment", label: "Investment", classification: "asset" },
  { value: "other_asset", label: "Other asset", classification: "asset" },
  { value: "credit_card", label: "Credit card", classification: "debt" },
  { value: "loan", label: "Loan", classification: "debt" },
  { value: "mortgage", label: "Mortgage", classification: "debt" },
  { value: "other_debt", label: "Other debt", classification: "debt" },
];

export const SUPPORTED_CURRENCY_OPTIONS = [
  "USD",
  "EUR",
  "GBP",
  "CAD",
  "JPY",
  "AUD",
  "CHF",
  "CNY",
  "HKD",
  "INR",
  "KWD",
  "MXN",
  "NZD",
  "SGD",
] as const;

export function today() {
  const now = new Date();
  return [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0"),
  ].join("-");
}

const DECIMAL_PATTERN = /^-?\d+(?:\.\d+)?$/;
const ZERO_DECIMAL_PATTERN = /^-?0+(?:\.0+)?$/;
const ISO_DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;

const MAX_NAME_LENGTH = 100;
const MAX_INSTITUTION_LENGTH = 80;
const MAX_NOTE_LENGTH = 240;

export function getAccountTypeOptions(
  classification: AccountClassification,
): AccountTypeOption[] {
  return ACCOUNT_TYPE_OPTIONS.filter(
    (option) => option.classification === classification,
  );
}

export function getAccountTypeLabel(accountType: ManualAccountType): string {
  return (
    ACCOUNT_TYPE_OPTIONS.find((option) => option.value === accountType)
      ?.label ?? accountType
  );
}

export function isValidDecimalString(value: string): boolean {
  return DECIMAL_PATTERN.test(value);
}

export function isZeroDecimalString(value: string): boolean {
  return ZERO_DECIMAL_PATTERN.test(value);
}

export function isValidCurrencyCode(
  value: string,
): value is (typeof SUPPORTED_CURRENCY_OPTIONS)[number] {
  return SUPPORTED_CURRENCY_OPTIONS.some((code) => code === value);
}

export function isValidIsoDate(value: string): boolean {
  const match = ISO_DATE_PATTERN.exec(value);
  if (!match) return false;
  const year = Number.parseInt(match[1], 10);
  const month = Number.parseInt(match[2], 10);
  const day = Number.parseInt(match[3], 10);
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  if (year === 0) return false;
  const candidate = new Date(value + "T00:00:00Z");
  return (
    candidate.getUTCFullYear() === year &&
    candidate.getUTCMonth() === month - 1 &&
    candidate.getUTCDate() === day
  );
}

type ValidationResult<T> =
  { ok: true; value: T } | { ok: false; errors: Record<string, string> };

function describeDecimalError(raw: string): string {
  if (raw.length > 40) return "Use at most 40 characters for the amount.";
  if (raw.includes(",") || /[$€£¥]/.test(raw)) {
    return "Enter digits and an optional decimal point only, without currency symbols or commas.";
  }
  return "Enter a valid decimal amount (for example 0.00, 1250.50, or -312.40).";
}

export function validateCreateAccount(
  draft: CreateManualAccountDraft,
): ValidationResult<CreateManualAccountInput> {
  const errors: Record<string, string> = {};
  const trimmedName = draft.name.trim();
  const trimmedCurrency = draft.currency.trim();
  const trimmedInstitution = draft.institutionName.trim();
  const trimmedAmount = draft.openingBalanceAmount.trim();
  const trimmedDate = draft.openingBalanceDate.trim();
  const trimmedNote = draft.openingBalanceNote.trim();

  if (!trimmedName) {
    errors.name = "Enter an account name.";
  } else if ([...trimmedName].length > MAX_NAME_LENGTH) {
    errors.name = `Account name must be ${MAX_NAME_LENGTH} characters or fewer.`;
  }

  if (draft.classification !== "asset" && draft.classification !== "debt") {
    errors.classification =
      "Choose whether this account is an asset or a debt.";
  }

  const allowedTypes = getAccountTypeOptions(draft.classification);
  if (!allowedTypes.some((option) => option.value === draft.accountType)) {
    errors.accountType = `Select an account type that matches ${draft.classification}.`;
  }

  if (!trimmedCurrency) {
    errors.currency = "Choose a currency.";
  } else if (!isValidCurrencyCode(trimmedCurrency)) {
    errors.currency = "Select a supported currency.";
  }

  if ([...trimmedInstitution].length > MAX_INSTITUTION_LENGTH) {
    errors.institutionName = `Institution or label must be ${MAX_INSTITUTION_LENGTH} characters or fewer.`;
  }

  let openingBalance: EnteredBalance | null = null;
  if (trimmedAmount || (trimmedDate && trimmedDate !== today())) {
    if (!trimmedAmount) {
      errors.openingBalanceAmount =
        "Enter an opening balance (use 0 for a zero balance) or clear the date.";
    } else if (
      trimmedAmount.length > 40 ||
      !isValidDecimalString(trimmedAmount)
    ) {
      errors.openingBalanceAmount = describeDecimalError(trimmedAmount);
    }

    if (!trimmedDate) {
      errors.openingBalanceDate =
        "Choose an as-of date for the opening balance.";
    } else if (!isValidIsoDate(trimmedDate)) {
      errors.openingBalanceDate = "Enter a valid calendar date (YYYY-MM-DD).";
    } else if (trimmedDate > today()) {
      errors.openingBalanceDate = "Choose today or an earlier date.";
    }

    if ([...trimmedNote].length > MAX_NOTE_LENGTH) {
      errors.openingBalanceNote = `Note must be ${MAX_NOTE_LENGTH} characters or fewer.`;
    }

    if (
      !errors.openingBalanceAmount &&
      !errors.openingBalanceDate &&
      !errors.openingBalanceNote &&
      !errors.currency
    ) {
      openingBalance = {
        amount: trimmedAmount,
        currency: trimmedCurrency,
        asOfDate: trimmedDate,
        ...(trimmedNote ? { note: trimmedNote } : {}),
      };
    }
  } else if (trimmedNote) {
    errors.openingBalanceAmount =
      "Enter an opening balance amount and date to attach a note, or clear the note.";
  }

  if (Object.keys(errors).length > 0) {
    return { ok: false, errors };
  }

  return {
    ok: true,
    value: {
      name: trimmedName,
      classification: draft.classification,
      accountType: draft.accountType,
      currency: trimmedCurrency,
      ...(trimmedInstitution ? { institutionName: trimmedInstitution } : {}),
      openingBalance,
    },
  };
}

export function validateRenameAccount(
  currentName: string,
  nextName: string,
): ValidationResult<string> {
  const trimmed = nextName.trim();
  if (!trimmed) {
    return { ok: false, errors: { name: "Enter a new account name." } };
  }
  if ([...trimmed].length > MAX_NAME_LENGTH) {
    return {
      ok: false,
      errors: {
        name: `Account name must be ${MAX_NAME_LENGTH} characters or fewer.`,
      },
    };
  }
  if (trimmed === currentName.trim()) {
    return {
      ok: false,
      errors: { name: "Enter a different name to rename this account." },
    };
  }
  return { ok: true, value: trimmed };
}

export function validateDatedBalance(
  accountCurrency: string,
  draft: DatedBalanceDraft,
): ValidationResult<EnteredBalance> {
  const errors: Record<string, string> = {};
  const trimmedCurrency = accountCurrency.trim();
  const trimmedAmount = draft.amount.trim();
  const trimmedDate = draft.asOfDate.trim();
  const trimmedNote = draft.note.trim();

  if (!isValidCurrencyCode(trimmedCurrency)) {
    errors.currency =
      "Account currency must be a valid 3-letter uppercase code.";
  }

  if (!trimmedAmount) {
    errors.amount = "Enter a balance amount (use 0 for a zero balance).";
  } else if (
    trimmedAmount.length > 40 ||
    !isValidDecimalString(trimmedAmount)
  ) {
    errors.amount = describeDecimalError(trimmedAmount);
  }

  if (!trimmedDate) {
    errors.asOfDate = "Choose the date for this balance.";
  } else if (!isValidIsoDate(trimmedDate)) {
    errors.asOfDate = "Enter a valid calendar date (YYYY-MM-DD).";
  } else if (trimmedDate > today()) {
    errors.asOfDate = "Choose today or an earlier date.";
  }

  if ([...trimmedNote].length > MAX_NOTE_LENGTH) {
    errors.note = `Note must be ${MAX_NOTE_LENGTH} characters or fewer.`;
  }

  if (Object.keys(errors).length > 0) {
    return { ok: false, errors };
  }

  return {
    ok: true,
    value: {
      amount: trimmedAmount,
      currency: trimmedCurrency,
      asOfDate: trimmedDate,
      ...(trimmedNote ? { note: trimmedNote } : {}),
    },
  };
}
