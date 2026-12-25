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
/** Names of columns that hold money only one way, or money that did not move. */
const NOT_AMOUNT =
  /balance|\bbal\b|debit|credit|withdraw|deposit|inflow|outflow|charge|payment|\bin\b|\bout\b|original|foreign|fee|tax|price|quantity|number|\bno\b|#/i;
const NOT_MERCHANT =
  /categor|type|status|address|city|\bstate\b|country|zip|postal|phone|\bid\b|code|number|reference|memo|account|card|currency/i;
const MONEY_IN = /^(credit|cr|c|deposit|payment|refund|return)$/i;
const MONEY_OUT =
  /^(debit|dr|d|withdrawal|purchase|sale|charge|fee|interest)$/i;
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

type Column = { name: string; values: string[] };

/** What the names and values of a file make clear. The rest stays empty. */
export function suggest(file: CsvFile): Suggestions {
  if (isUneven(file)) return { date: "", amount: "", merchant: "", format: "" };
  const rows = file.rows.filter((cells) => fits(cells, file));
  // Also those that can't be chosen, because the right one may be among them.
  const all = file.header.map((name, at) => ({
    name,
    values: rows.map((row) => row[at]),
  }));
  const holding = (test: (value: string) => unknown) =>
    all.filter(({ values }) => most(values, test));

  /** By name, or else the only one that is left. */
  function pick(
    found: readonly Column[],
    names: readonly RegExp[],
    left: readonly Column[],
  ) {
    if (found.some(({ name }) => file.doubled.includes(name))) return "";
    const named = found.map(({ name }) => name).filter(Boolean);
    return (
      byName(named, names) ??
      (left.length === 1 && named.includes(left[0].name) ? left[0].name : "")
    );
  }

  // A posted date that is missing in some rows gives way to one that never is.
  const dated = holding(isDate);
  const size = ({ values }: Column) => values.filter(isDate).length;
  const largest = Math.max(...dated.map(size));
  const dates = dated.filter((column) => size(column) === largest);
  const date = pick(dates, DATE_NAMES, dates);

  const amount = pick(
    holding((value) => readAmount(value)).filter(
      ({ name }) => !NOT_AMOUNT.test(name),
    ),
    AMOUNT_NAMES,
    // Whole numbers alone could count anything. A second column with cents could be the
    // other half of the amounts, or a balance.
    all.filter(({ values }) =>
      values.some((value) => /\.\d\d\W*$/.test(value) && readAmount(value)),
    ),
  );

  const texts = holding((value) => /\p{L}/u.test(value)).filter(
    ({ name }) => !NOT_MERCHANT.test(name),
  );
  const merchant = pick(
    texts,
    MERCHANT_NAMES,
    // Two words that repeat are more likely a kind than a merchant.
    texts.filter(({ values }) => new Set(values).size > 2),
  );

  return { date, amount, merchant, format: suggestFormat(file, date) };
}

/** Whether a column says of each amount that it went in or out, and which one. */
function directions(file: CsvFile) {
  for (const column of file.columns) {
    const values = valuesOf(file, column).filter(Boolean);
    const incoming = values.filter((value) => MONEY_IN.test(value)).length;
    const outgoing = values.filter((value) => MONEY_OUT.test(value)).length;
    if (values.length && incoming + outgoing === values.length)
      return { column, both: incoming > 0 && outgoing > 0 };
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
  // Half of the amounts, as in a "Credit" column, would need the opposite of the rest.
  if (!column || NOT_AMOUNT.test(column)) return null;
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
