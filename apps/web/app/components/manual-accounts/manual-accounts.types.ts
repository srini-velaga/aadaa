export type AccountClassification = "asset" | "debt";

export type ManualAccountType =
  | "checking"
  | "savings"
  | "cash"
  | "investment"
  | "other_asset"
  | "credit_card"
  | "loan"
  | "mortgage"
  | "other_debt";

export interface ManualBalanceSnapshot {
  /** Exact decimal string (e.g. "0.00", "4285.50", "-312.40"). Never a JS number. */
  amount: string | null;
  /** Explicit ISO 4217 currency code tied to the account. */
  currency: string;
  /** ISO calendar date (YYYY-MM-DD). */
  asOfDate: string;
  /** Optional note describing this snapshot or correction. */
  note?: string;
}

export type EnteredBalance = ManualBalanceSnapshot & { amount: string };

export interface ManualAccountRecord {
  originalName?: string;
  nickname?: string | null;
  readOnly?: boolean;
  /** A read-only account that can be archived, because its bank is disconnected. */
  archivable?: boolean;
  /** The bank's account that this typed-in one turned out to be. */
  continuedBy?: string;
  /** An archived account that counts until that bank's account has a balance. */
  stillCounts?: boolean;
  /** An archived account of a bank that aadaa reads again through a new connection. */
  mayBeTwice?: boolean;
  historyFailed?: boolean;
  /** Bank transactions that could not be saved, so its history is partial. */
  unsavedTransactions?: number;
  id: string;
  name: string;
  classification: AccountClassification;
  accountType: ManualAccountType;
  currency: string;
  /** Null means no balance has been recorded yet (distinct from "0.00"). */
  currentBalance: ManualBalanceSnapshot | null;
  /** Dated balance snapshots retained for history (newest first). */
  balanceHistory: readonly ManualBalanceSnapshot[];
  /** ISO date or timestamp when archived; null while active. */
  archivedAt: string | null;
  /** Optional institution or label (manual metadata only). */
  institutionName?: string;
  /** The last digits of a bank account's number, if the bank tells. */
  mask?: string;
}

export interface CreateManualAccountDraft {
  name: string;
  classification: AccountClassification;
  accountType: ManualAccountType;
  currency: string;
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
  currency: string;
  institutionName?: string;
  /** Explicit null when omitted; exact decimal snapshot when provided (including "0" / "0.00"). */
  openingBalance: EnteredBalance | null;
}

export interface RenameManualAccountInput {
  accountId: string;
  name: string;
}

export interface RecordDatedBalanceInput {
  accountId: string;
  amount: string;
  currency: string;
  asOfDate: string;
  note?: string;
}

export interface ArchiveManualAccountInput {
  accountId: string;
}

export interface ManualAccountSaved {
  ok: true;
  message: string;
  /** The new account. Left out where the save turned out to be an earlier one. */
  created?: string;
}

export type ManualAccountActionResult =
  | ManualAccountSaved
  | { ok: false; error: string; fieldErrors?: Record<string, string> };

export interface ManualAccountCallbacks {
  onCreateAccount: (
    input: CreateManualAccountInput,
  ) => Promise<ManualAccountActionResult>;
  onNickname?: (
    accountId: string,
    nickname: string,
  ) => Promise<ManualAccountActionResult>;
  onRenameAccount: (
    input: RenameManualAccountInput,
  ) => Promise<ManualAccountActionResult>;
  onRecordBalance: (
    input: RecordDatedBalanceInput,
  ) => Promise<ManualAccountActionResult>;
  onArchiveAccount: (
    input: ArchiveManualAccountInput,
  ) => Promise<ManualAccountActionResult>;
  /** Left out where an archived account stays archived. */
  onRestoreAccount?: (
    input: ArchiveManualAccountInput,
  ) => Promise<ManualAccountActionResult>;
  /** Before a link to what the account will hold. Left out where nobody knows. */
  onOpenForecast?: (id: string) => void;
}
