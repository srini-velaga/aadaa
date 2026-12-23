export type AccountClassification = "asset" | "debt";

export type ManualAssetAccountType =
  "checking" | "savings" | "cash" | "investment" | "other_asset";

export type ManualDebtAccountType =
  "credit_card" | "loan" | "mortgage" | "other_debt";

export type ManualAccountType = ManualAssetAccountType | ManualDebtAccountType;

/** Explicit 3-letter uppercase ISO 4217 currency code (e.g. "USD", "EUR"). */
export type CurrencyCode = string;

export interface ManualBalanceSnapshot {
  /** Exact decimal string (e.g. "0.00", "4285.50", "-312.40"). Never a JS number. */
  amount: string;
  /** Explicit ISO 4217 currency code tied to the account. */
  currency: CurrencyCode;
  /** ISO calendar date (YYYY-MM-DD). */
  asOfDate: string;
  /** Optional note describing this snapshot or correction. */
  note?: string;
}

export interface ManualAccountRecord {
  id: string;
  name: string;
  classification: AccountClassification;
  accountType: ManualAccountType;
  currency: CurrencyCode;
  /** Null means no balance has been recorded yet (distinct from "0.00"). */
  currentBalance: ManualBalanceSnapshot | null;
  /** Dated balance snapshots retained for history preview (newest first recommended). */
  balanceHistory: readonly ManualBalanceSnapshot[];
  /** ISO date or timestamp when archived; null while active. */
  archivedAt: string | null;
  /** Optional institution or label (manual metadata only). */
  institutionName?: string;
}

export interface CreateManualAccountDraft {
  name: string;
  classification: AccountClassification;
  accountType: ManualAccountType;
  currency: CurrencyCode;
  institutionName: string;
  openingBalanceAmount: string;
  openingBalanceDate: string;
  openingBalanceNote: string;
}

export interface DatedBalanceDraft {
  amount: string;
  asOfDate: string;
  note: string;
}

export interface CreateManualAccountInput {
  name: string;
  classification: AccountClassification;
  accountType: ManualAccountType;
  currency: CurrencyCode;
  institutionName?: string;
  /** Explicit null when omitted; exact decimal snapshot when provided (including "0" / "0.00"). */
  openingBalance: ManualBalanceSnapshot | null;
}

export interface RenameManualAccountInput {
  accountId: string;
  name: string;
}

export interface RecordDatedBalanceInput {
  accountId: string;
  amount: string;
  currency: CurrencyCode;
  asOfDate: string;
  note?: string;
}

export interface ArchiveManualAccountInput {
  accountId: string;
}

export type ManualAccountActionResult =
  | { ok: true; message?: string }
  | { ok: false; error: string; fieldErrors?: Record<string, string> };

export interface ManualAccountCallbacks {
  onCreateAccount?: (
    input: CreateManualAccountInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
  onRenameAccount?: (
    input: RenameManualAccountInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
  onRecordBalance?: (
    input: RecordDatedBalanceInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
  onArchiveAccount?: (
    input: ArchiveManualAccountInput,
  ) => ManualAccountActionResult | Promise<ManualAccountActionResult>;
}
