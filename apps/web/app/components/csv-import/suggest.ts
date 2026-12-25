import type {
  AccountKind,
  ImportAccount,
  Mapping,
  PositiveAmounts,
} from "./csv-import.types";
import { fits, type CsvFile } from "./read-csv";
import { formatOf, isDate, readAmount, readOneOfTwo } from "./read-values";

// Names in the order in which they are preferred. The ledger keeps the posted date.
const DATE_NAMES = [/post|clear|settle/i, /^date$/i, /trans/i];
const MERCHANT_NAMES = [
  /merchant|payee/i,
  /^(transaction )?(description|name)$/i,
  /description/i,
];
const PLAIN_AMOUNT = /^amount\b/i;
/** Names of columns that hold money only one way, or money that did not move. */
const NOT_AMOUNT =
  /balance|\bbal\b|debit|credit|\bdr\b|\bcr\b|withdraw|deposit|inflow|outflow|charge|payment|refund|paid|received|spent|income|expense|addition|subtraction|\bin\b|\bout\b|original|foreign|fee|tax|price|quantity|total/i;
const MONEY_OUT = /debit|\bdr\b|withdraw|outflow|\bout\b|spent|expense/i;
const MONEY_IN = /credit|\bcr\b|deposit|inflow|\bin\b|received|income/i;
const NOT_DATE = /due|birth|expir|statement/i;
const NOT_MERCHANT =
  /categor|type|status|address|city|\bstate\b|country|zip|postal|phone|\bid\b|code|number|reference|memo|account|card|currency/i;
/** Numbers that name something, and balances, which can stand beside any amount. */
const NOT_A_RIVAL =
  /balance|\bbal\b|^(?!.*amount).*(number|\bno\b|#|\bid\b|card|account|\bcheck\b|zip|postal|code|reference|phone)/i;
/** Accounts whose files are mostly money going out. */
const SPENDING: Partial<Record<AccountKind, string>> = {
  credit_card: "a card",
  checking: "a checking account",
  cash: "a cash account",
};

export type Suggestions = Pick<
  Mapping,
  "date" | "format" | "merchant" | "layout" | "amount" | "out" | "in"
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

/** Whether it could be an amount, however it is written and whatever this account takes. */
const isNumber = (value: string) =>
  /\d/.test(value) &&
  !isDate(value) &&
  !/\p{L}.*\p{L}.*\p{L}.*\p{L}/u.test(value);

const CURRENCIES = new Set(Intl.supportedValuesOf("currency"));

/** Whether a name, or a column beside it, says that the amounts are in another currency. */
const isForeign = (name: string, all: readonly Column[], currency: string) =>
  (name.includes("$") && !readAmount("$1", currency)) ||
  name
    .match(/\b[A-Z]{3}\b/g)
    ?.some((code) => CURRENCIES.has(code) && code !== currency) ||
  all.some(
    (column) =>
      /currency/i.test(column.name) &&
      !/original|foreign/i.test(column.name) &&
      column.values.some((value) => value && value.toUpperCase() !== currency),
  );

const names = (columns: readonly Column[]) =>
  columns.map(({ name }) => name).filter(Boolean);

/** The name of the only column there is, if it passes. */
const only = (
  columns: readonly Column[],
  test: (column: Column) => boolean = () => true,
) => (columns.length === 1 && test(columns[0]) ? columns[0].name : "");

const NO_TWO = { layout: "one", out: "", in: "" } as const;
const NOTHING: Suggestions = {
  date: "",
  format: "",
  merchant: "",
  amount: "",
  ...NO_TWO,
};

/** What the names and values of a file make clear. The rest stays empty. */
export function suggest(file: CsvFile, currency: string): Suggestions {
  if (isUneven(file)) return NOTHING;
  const rows = file.rows.filter((cells) => fits(cells, file));
  // Also those that can't be chosen, because the right one may be among them.
  const all = file.header.map((name, at) => ({
    name,
    values: rows.map((row) => row[at]),
  }));
  const holding = (test: (value: string) => unknown) =>
    all.filter(({ values }) => most(values, test));
  const isDoubled = ({ name }: Column) => file.doubled.includes(name);

  // A posted date that is missing in some rows gives way to one that never is.
  const dated = holding(isDate).filter(({ name }) => !NOT_DATE.test(name));
  const size = ({ values }: Column) => values.filter(isDate).length;
  const largest = Math.max(...dated.map(size));
  const dates = dated.filter((column) => size(column) === largest);
  const date = dated.some(isDoubled)
    ? ""
    : (byName(names(dates), DATE_NAMES) ?? only(dates));

  // One that is plainly called so, or else the only column that could be it. Where
  // others hold amounts too, it could be one half of them, or a balance.
  const plain = all.filter(({ name }) => PLAIN_AMOUNT.test(name));
  const amount = only(
    plain.length
      ? plain
      : all.filter(
          ({ name, values }) =>
            !NOT_A_RIVAL.test(name) && values.some(isNumber),
        ),
    ({ name, values }) =>
      !NOT_AMOUNT.test(name) &&
      !isForeign(name, all, currency) &&
      most(values, (value) => readAmount(value, currency)) &&
      // Whole numbers alone could count anything.
      (/amount/i.test(name) || values.some((value) => /\.\d/.test(value))),
  );

  const texts = holding((value) => /\p{L}/u.test(value)).filter(
    ({ name }) => !NOT_MERCHANT.test(name),
  );
  const merchant = texts.some(isDoubled)
    ? ""
    : (byName(names(texts), MERCHANT_NAMES) ??
      // Two words that repeat are more likely a kind than a merchant.
      only(texts.filter(({ values }) => new Set(values).size > 2)));

  return {
    date,
    format: suggestFormat(file, date),
    merchant,
    ...(amount
      ? { ...NO_TWO, amount }
      : { amount, ...suggestTwo(all, currency) }),
  };
}

/** The columns for money out and money in, if most rows have an amount in one of them. */
function suggestTwo(
  all: readonly Column[],
  currency: string,
): Pick<Suggestions, "layout" | "out" | "in"> {
  const named = (name: RegExp, other: RegExp) =>
    all.filter(
      (column) =>
        name.test(column.name) &&
        !other.test(column.name) &&
        !NOT_A_RIVAL.test(column.name),
    );
  const [out, ...outs] = named(MONEY_OUT, MONEY_IN);
  const [into, ...ins] = named(MONEY_IN, MONEY_OUT);
  // More than one of a kind also covers a doubled name.
  if (!out || !into || outs.length || ins.length) return NO_TWO;
  if ([out, into].some(({ name }) => isForeign(name, all, currency)))
    return NO_TWO;
  const amounts = out.values.map((value, at) =>
    readOneOfTwo(value, into.values[at], currency),
  );
  return most(amounts, Boolean)
    ? { layout: "two", out: out.name, in: into.name }
    : NO_TWO;
}

/**
 * What a plain amount means, with the reason for the owner to judge. When no amount is
 * negative, nothing shows which way each one went, so there is no suggestion.
 */
export function suggestSign(
  file: CsvFile,
  column: string,
  { kind, currency }: Pick<ImportAccount, "kind" | "currency">,
): SignSuggestion | "none negative" | null {
  if (!column) return null;
  const values = valuesOf(file, column);
  const amounts = values.flatMap((value) => readAmount(value, currency) ?? []);
  if (amounts.length * 2 <= values.length) return null;
  const isMinus = (amount: string) => amount.startsWith("-");
  if (!amounts.some(isMinus)) return "none negative";
  // It holds only a part of the amounts, which can need the opposite of the rest.
  if (NOT_AMOUNT.test(column)) return null;
  const account = SPENDING[kind];
  if (account && most(amounts, isMinus))
    return {
      positive: "money_in",
      reason: `Most amounts are negative, and this is ${account}.`,
    };
  // Elsewhere a plain amount can be either.
  if (kind === "credit_card" && most(amounts, (amount) => !isMinus(amount)))
    return {
      positive: "money_out",
      reason: "Most amounts are positive, and this is a card.",
    };
  return null;
}
