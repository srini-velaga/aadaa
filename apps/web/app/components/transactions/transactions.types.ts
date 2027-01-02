export type TransactionStatus = "posted" | "pending";

export interface TransactionAccountOption {
  id: string;
  name: string;
}

export interface TransactionCategoryOption {
  id: string;
  label: string;
  /** Whether money out in it counts as spending. */
  spending: boolean;
  /** How it counts, for one that the person added. */
  own?: CountsAs;
}

export type CountsAs = "spending" | "income" | "not_counted";

export interface NewCategory {
  name: string;
  countsAs: CountsAs;
}

export type AddCategoryResult =
  { ok: true; id: string } | { ok: false; error: string };

export type AddCategory = (input: NewCategory) => Promise<AddCategoryResult>;

/** Why a transaction is not in income and spending: a finance rule or the owner. */
export interface TransactionExclusion {
  kind:
    | "internal_transfer"
    | "card_payment"
    | "pending"
    | "unsupported_currency"
    | "uncategorized"
    | "not_counted_category"
    | "left_out_by_owner";
  /** The other owned account, or null when only one side is known. */
  counterpartAccountId: string | null;
}

/** Another transaction that may be the other side of the same move. */
export interface TransactionTransfer {
  outflowId: string;
  inflowId: string;
  other: Pick<
    TransactionRecord,
    "id" | "accountId" | "merchant" | "amount" | "currency" | "date"
  >;
  /** Only a matched pair counts as one move. Review waits for the owner. */
  state: "matched" | "review" | "separate";
  /** The owner's answer, or null without one. */
  accepted: boolean | null;
}

/** What a payment to a card that isn't linked says about all payments to that card. */
export interface UnlinkedCard {
  payments: number;
  /** Whether the person said that they count as spending. */
  counted: boolean;
  /** Whether it is linked by now. Then only payments from before that are left. */
  linked: boolean;
  /** The newest one. */
  latest: boolean;
}

export interface TransactionRecord {
  id: string;
  accountId: string;
  merchant: string | null;
  /** Exact signed decimal string. Inflows positive, outflows negative. Never a JS number. */
  amount: string;
  /** ISO 4217 currency code of the account. */
  currency: string;
  /** ISO calendar date (YYYY-MM-DD). */
  date: string;
  status: TransactionStatus;
  /** Original category. Edits never change it. */
  providerCategory: string | null;
  /** The person's own category for this one, or null to follow the others. */
  categoryOverride: string | null;
  /** What the person's rule for it gives. Null when none applies here. */
  ruleCategory: string | null;
  /** Null for an older rule, for exactly this merchant. Left out by an older API. */
  ruleKeyword?: string | null;
  /** Our own label for one without an original category. Left out by an older API. */
  automaticCategory?: string | null;
  exclusion: TransactionExclusion | null;
  /** Only for a payment to a card whose purchases are missing. */
  unlinkedCard?: UnlinkedCard | null;
  /** Left out by an API from before RKI-109. */
  transfers?: readonly TransactionTransfer[];
}

/** Empty strings mean "no filter". */
export interface TransactionFilters {
  search: string;
  accountId: string;
  /** Inclusive ISO calendar dates. Only form values can hold an unfinished date. */
  dateFrom: string;
  dateTo: string;
  status: "" | TransactionStatus;
  /** A category id or UNCATEGORIZED_FILTER, matched on the category in effect. */
  categoryId: string;
  /** Only what belongs to this, for someone who came from what they watch. */
  watch: { id: string; name: string } | null;
}

export interface TransactionQuery {
  filters: TransactionFilters;
  /** Opaque value from the previous page's nextCursor. Null asks for the first page. */
  cursor: string | null;
}

/** Bank transactions that could not be saved, so the results may lack them. */
export interface TransactionCoverageGap {
  /** Null for a bank account that was not added here. */
  accountId: string | null;
  count: number;
}

export interface TransactionPage {
  /**
   * Pending first, then newest first. Later pages then only add rows below the
   * ones on screen. May be empty while nextCursor is set.
   */
  items: readonly TransactionRecord[];
  nextCursor: string | null;
  coverageGaps: readonly TransactionCoverageGap[];
  /** Of every match, on all pages. Undefined where the API does not send them. */
  totals?: MatchTotals;
}

/** Income and spending of every match. The amounts are null when none counts. */
export interface MatchTotals {
  matches: number;
  counted: number;
  /** Transfers with both sides among the matches, which are one row each. */
  moves: number;
  currency: string;
  income: string | null;
  spending: string | null;
  net: string | null;
  /** Why the others do not count, most first. */
  excluded: readonly { kind: TransactionExclusion["kind"]; count: number }[];
  /** Counted for now, while the question about a transfer waits. */
  mayBeTransfers: number;
}

export type DownloadFormat = "csv" | "json";

export type DownloadTransactions = (input: {
  format: DownloadFormat;
  filters: TransactionFilters;
  /** From the authenticator app, entered for this download. */
  code: string;
}) => Promise<
  | { value: { transactions: number; content: string }; problem?: undefined }
  | { value?: undefined; problem: string }
>;

/** Errors are shown to the person, so they must be safe to display. */
export type LoadTransactionsResult =
  { ok: true; page: TransactionPage } | { ok: false; error: string };

export interface UpdateCategoryInput {
  transactionId: string;
  categoryOverride: string | null;
}

/** What a change to one transaction can also change in others. */
export type SettledChange = Pick<
  TransactionRecord,
  "exclusion" | "transfers" | "ruleCategory" | "unlinkedCard"
>;

/** Another category can also change whether it counts, and as which transfer. */
export type UpdateCategoryResult =
  | {
      ok: true;
      change?: SettledChange;
      /** Other transactions that changed with it, such as the other side of a pair. */
      others?: readonly TransactionRecord[];
    }
  | { ok: false; error: string };

/** The most that can be changed at once. The API refuses more. */
export const MAX_SELECTED = 100;

export interface SelectedRow {
  id: string;
  /** The one in effect now. */
  category: string | null;
  /** Only "changes" would change. The others say why not. */
  outcome: "changes" | "same" | "transfer" | "card_payment" | "not_found";
}

export type PreviewSelectionResult =
  { ok: true; rows: readonly SelectedRow[] } | { ok: false; error: string };

export type SaveSelectionResult =
  /** Those that changed, and others whose transfer changed with them. */
  | { ok: true; transactions: readonly TransactionRecord[] }
  /** Outdated when one of them changed in the meantime. Then nothing was saved. */
  | { ok: false; error: string; outdated?: boolean };

/** One category for several chosen transactions, for all of them or for none. */
export interface SelectionSource {
  preview: (input: {
    category: string;
    ids: readonly string[];
  }) => Promise<PreviewSelectionResult>;
  save: (input: {
    category: string;
    /** With the category that the person saw. */
    rows: readonly Pick<SelectedRow, "id" | "category">[];
  }) => Promise<SaveSelectionResult>;
}

/** Always using a category for a keyword in the description of a transaction. */
export interface RuleInput {
  transactionId: string;
  category: string;
  /** Null asks for a suggestion. */
  keyword: string | null;
}

export interface RuleMatch extends Pick<
  TransactionRecord,
  "id" | "amount" | "currency" | "date"
> {
  merchant: string;
  /** Whether it would get another category. */
  changes: boolean;
}

export interface RulePreview {
  keyword: string;
  /** What is always used for this keyword now, if anything. */
  ruleCategory: string | null;
  /** How many existing transactions contain the keyword. */
  matches: number;
  /** How many of them would get another category, with the one it started from. */
  changes: number;
  /** The newest matches, those that change first. Not always every one. */
  transactions: readonly RuleMatch[];
  /** How many people or merchants the matches seem to name, with a few of them. */
  parties: number;
  examples: readonly string[];
}

export type PreviewRuleResult =
  | { ok: true; preview: RulePreview }
  /** Asking the same again does not help when it was refused. */
  | { ok: false; error: string; refused?: boolean };

export interface RuleChoice {
  category: string;
  keyword: string;
  /** How many existing transactions may change. Null is for new ones only. */
  agreedChanges: number | null;
}

export type SaveRuleInput = RuleChoice & Pick<RuleInput, "transactionId">;

export type SaveRuleResult =
  | {
      ok: true;
      /** The one it started from, as it is now. */
      transaction: TransactionRecord;
      /** Others whose transfer changed with it. */
      others: readonly TransactionRecord[];
    }
  | { ok: false; error: string };

export interface RuleSource {
  preview: (input: RuleInput) => Promise<PreviewRuleResult>;
  save: (input: SaveRuleInput) => Promise<SaveRuleResult>;
}

export type RuleSaveStatus =
  | (RuleChoice & { status: "saving" })
  | (RuleChoice & { status: "failed"; error: string })
  | { status: "saved"; message: string };

export interface UpdateLeftOutInput {
  transactionId: string;
  leftOut: boolean;
}

/** Bringing a transaction back can uncover another reason to exclude it. */
export type UpdateLeftOutResult =
  | ({ ok: true } & Pick<TransactionRecord, "exclusion" | "unlinkedCard">)
  | { ok: false; error: string };

export interface AnswerCardInput {
  transactionId: string;
  counted: boolean;
  /** How many payments to the card the person has seen. */
  payments: number;
}

export type AnswerCardResult =
  /** Every payment to the card. */
  | { ok: true; transactions: readonly TransactionRecord[] }
  /** Outdated when the payments changed in the meantime. */
  | { ok: false; error: string; outdated?: boolean };

export type CardSaveStatus =
  | { status: "saving" }
  | { status: "failed"; error: string }
  | { status: "saved" };

export interface AnswerTransferInput {
  outflowId: string;
  inflowId: string;
  /** Null takes an answer back. */
  accepted: boolean | null;
}

export type AnswerTransferResult =
  | {
      ok: true;
      state: TransactionTransfer["state"];
      /** Every transaction that the answer can change. */
      transactions: readonly TransactionRecord[];
    }
  /** An unconfirmed answer may have been saved. Any other failure was a refusal. */
  | { ok: false; error: string; unconfirmed?: boolean };

/** An answer that was saved beside the list, with the transactions it changed. */
export type AnsweredElsewhere = Pick<
  AnswerTransferInput,
  "outflowId" | "inflowId"
> & { transactions: readonly TransactionRecord[]; unconfirmed?: boolean };

/** Never rejects. */
export type AnswerTransfer = (
  input: AnswerTransferInput,
) => Promise<AnswerTransferResult>;

export type TransferSaveStatus = AnswerTransferInput &
  (
    | { status: "saving" }
    | { status: "saved" }
    | { status: "failed"; error: string; unconfirmed?: boolean }
  );

export type LeftOutSaveStatus =
  | { status: "saving"; leftOut: boolean }
  | { status: "failed"; leftOut: boolean; error: string }
  | { status: "saved"; message: string };

export type CategorySaveStatus =
  | { status: "saving"; categoryOverride: string | null }
  | { status: "failed"; categoryOverride: string | null; error: string }
  | { status: "saved"; message: string };
