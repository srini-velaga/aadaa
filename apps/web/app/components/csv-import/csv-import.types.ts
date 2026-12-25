import type { components } from "@finance/api-client";

type Schemas = components["schemas"];
export type ImportPreview = Schemas["ImportPreview"];
export type PastImport = Schemas["Import"];
export type DateFormat = Schemas["DateFormat"];
export type PositiveAmounts = Schemas["PositiveAmounts"];

export type AccountKind = Schemas["AccountType"];

export type ImportAccount = {
  id: string;
  name: string;
  kind: AccountKind;
  currency: string;
  archived_at: string | null;
};

/** What the owner says about a file. Empty until they choose. */
export type Mapping = {
  date: string;
  format: DateFormat | "";
  merchant: string;
  /** Whether one column has all amounts, or money out and money in have one each. */
  layout: "one" | "two";
  /** These two count with one column only. */
  amount: string;
  positive: PositiveAmounts | "";
  /** These two count with two columns only. */
  out: string;
  in: string;
};

export type ImportRequest = {
  accountId: string;
  fileName: string;
  /** The original bytes, so that the API can check the encoding. */
  content: Uint8Array;
  mapping: Mapping;
};

export type Problems = Partial<Record<keyof Mapping, string>>;

export type CheckResult =
  | { state: "checked"; preview: ImportPreview }
  /** Nothing was added, but without an answer the file may be waiting. */
  | {
      state: "refused";
      problem: string | null;
      fields: Problems;
      unanswered?: boolean;
    };

export type ConfirmResult =
  /** By an earlier try, when its answer was lost and the choices were others. */
  | { state: "added"; added: number; earlier: boolean }
  /** The file has to be checked again, for this reason. Nothing was added by this try. */
  | { state: "changed"; why: string }
  /** No clear answer, so the rows may have been added. Trying again adds none twice. */
  | { state: "unsure" };

export type ImportSource = {
  check: (request: ImportRequest) => Promise<CheckResult>;
  confirm: (
    id: string,
    choices: { skip_lines: number[]; keep_lines: number[] },
  ) => Promise<ConfirmResult>;
  /** Undoes an import, or deletes the file of one that was not confirmed. */
  undo: (id: string) => Promise<boolean>;
  /** Null when they could not be loaded. */
  loadImports: () => Promise<PastImport[] | null>;
};
