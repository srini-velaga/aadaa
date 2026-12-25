import type { AccountKind, Mapping, PositiveAmounts } from "./csv-import.types";
import { fits, type CsvFile } from "./read-csv";
import { formatOf, isDate, readAmount } from "./read-values";

// Names in the order in which they are preferred. The ledger keeps the posted date.
const DATE_NAMES = [/post|clear|settle/i, /^date$/i, /trans/i];
const AMOUNT_NAMES = [/^(transaction )?amount\b/i, /amount|\bamt\b/i];
const MERCHANT_NAMES = [
  /merchant|payee/i,
  /^(transaction )?(description|name)$/i,
  /description/i,
];
const NOT_AMOUNT =
  /\bbal|debit|credit|withdraw|deposit|charge|payment|\bin\b|\bout\b|original|foreign|fee|tax|price|quantity|number|\bno\b|#/i;
const NOT_MERCHANT =
  /categor|type|status|address|city|\bstate\b|country|zip|postal|phone|\bid\b|code|number|reference|memo|account|card|currency/i;
const DIRECTION = /^(debit|dr|withdrawal|credit|cr|deposit)$/i;
const MONEY_IN = /^(credit|cr|deposit)$/i;
/** Accounts whose files are mostly money going out. */
const SPENDING: Partial<Record<AccountKind, string>> = {
  credit_card: "a card",
  checking: "a checking account",
  cash: "a cash account",
};

export type Suggestions = Pick<
  Mapping,
  "date" | "amount" | "merchant" | "format"
>;
export type SignSuggestion = { positive: PositiveAmounts; reason: string };

export const valuesOf = (file: CsvFile, column: string) => {
  const at = file.header.indexOf(column);
  return file.rows.filter((cells) => fits(cells, file)).map((row) => row[at]);
};

const most = <T>(values: readonly T[], test: (value: T) => unknown) =>
  values.filter(test).length * 2 > values.length;

/** Whether most rows don't line up with the names, as with lines above them. */
export const isUneven = (file: CsvFile) =>
  most(file.rows, (cells) => !fits(cells, file));

/** The only one that the first fitting name leaves, or none if that is unclear. */
function byName(columns: readonly string[], names: readonly RegExp[]) {
  for (const name of names) {
    const found = columns.filter((column) => name.test(column));
    if (found.length) return found.length === 1 ? found[0] : "";
  }
  return undefined;
}

const only = (columns: readonly string[]) =>
  columns.length === 1 ? columns[0] : "";

/** The format that every date in a column fits, or none. */
export function suggestFormat(file: CsvFile, column: string) {
  // Rows that were not read could hold another one.
  if (!column || !file.complete) return "";
  // A closing row such as "Total" has no date.
  const dates = valuesOf(file, column).filter((value) => /\d/.test(value));
  const formats = new Set(dates.map(formatOf));
  const [format] = formats;
  return formats.size === 1 && format ? format : "";
}

/** What the names and values of a file make clear. The rest stays empty. */
export function suggest(file: CsvFile): Suggestions {
  if (isUneven(file)) return { date: "", amount: "", merchant: "", format: "" };
  const values = new Map(
    file.columns.map((column) => [column, valuesOf(file, column)]),
  );
  const holding = (test: (value: string) => unknown) =>
    file.columns.filter((column) => most(values.get(column)!, test));

  // A posted date that is missing in some rows gives way to one that never is.
  const dated = holding(isDate);
  const size = (column: string) => values.get(column)!.filter(isDate).length;
  const largest = Math.max(...dated.map(size));
  const dates = dated.filter((column) => size(column) === largest);
  const date = only(dates) || byName(dates, DATE_NAMES) || "";

  const amounts = holding((value) => readAmount(value)).filter(
    (column) => !NOT_AMOUNT.test(column),
  );
  const amount =
    byName(amounts, AMOUNT_NAMES) ??
    // Whole numbers alone could count anything.
    only(
      amounts.filter((column) =>
        values.get(column)!.some((value) => /\.\d\d$/.test(value)),
      ),
    );

  const texts = holding((value) => /\p{L}/u.test(value)).filter(
    (column) => !NOT_MERCHANT.test(column),
  );
  const merchant =
    byName(texts, MERCHANT_NAMES) ??
    // Two words that repeat are more likely a kind than a merchant.
    only(texts.filter((column) => new Set(values.get(column)).size > 2));

  return { date, amount, merchant, format: suggestFormat(file, date) };
}

/** Whether a column says of each amount that it went in or out, and which one. */
function directions(file: CsvFile) {
  for (const column of file.columns) {
    const values = valuesOf(file, column).filter(Boolean);
    if (values.length && values.every((value) => DIRECTION.test(value))) {
      const incoming = values.filter((value) => MONEY_IN.test(value)).length;
      return { column, both: incoming > 0 && incoming < values.length };
    }
  }
}

/**
 * What a plain amount means, with the reason for the owner to judge. The column's name
 * comes back instead when only another column tells money in from money out, because
 * then no choice reads every row correctly.
 */
export function suggestSign(
  file: CsvFile,
  column: string,
  kind: AccountKind,
): SignSuggestion | string | null {
  if (!column) return null;
  const amounts = valuesOf(file, column).flatMap(
    (value) => readAmount(value) ?? [],
  );
  const isMinus = (amount: string) => amount.startsWith("-");
  if (!amounts.some(isMinus)) {
    const found = directions(file);
    if (found) return found.both ? found.column : null;
  }
  const account = SPENDING[kind];
  if (account && most(amounts, isMinus))
    return {
      positive: "money_in",
      reason: `Most amounts have a minus sign, and this is ${account}.`,
    };
  // Elsewhere a plain amount can be either.
  if (kind === "credit_card" && most(amounts, (amount) => !isMinus(amount)))
    return {
      positive: "money_out",
      reason: "Most amounts have no minus sign, and this is a card.",
    };
  return null;
}
