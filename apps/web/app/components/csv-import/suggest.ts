import type { AccountKind, Mapping, PositiveAmounts } from "./csv-import.types";
import { fits, type CsvFile } from "./read-csv";
import { formatOf, isDate, readAmount } from "./read-values";

// Names in the order in which they are preferred. The ledger keeps the posted date.
const DATE_NAMES = [/post|clear|settle/i, /^date$/i, /trans/i];
const MERCHANT_NAMES = [
  /merchant|payee/i,
  /^(transaction )?(description|name)$/i,
  /description/i,
];
const NAMES_MERCHANT = /merchant|payee|description|\bname\b/i;
const PLAIN_AMOUNT = /^amount\b/i;
/** Names of columns that hold money only one way, or money that did not move. */
const NOT_AMOUNT =
  /balance|\bbal\b|debit|credit|\bdr\b|\bcr\b|withdraw|deposit|inflow|outflow|charge|payment|refund|paid|received|spent|\bin\b|\bout\b|original|foreign|fee|tax|price|quantity|total/i;
const NOT_DATE = /due|birth|expir|statement/i;
const NOT_MERCHANT =
  /categor|type|status|address|city|\bstate\b|country|zip|postal|phone|\bid\b|code|number|reference|memo|account|card|currency/i;
/** Numbers that name something, and balances, which can stand beside any amount. */
const NOT_A_RIVAL =
  /balance|\bbal\b|^(?!.*amount).*(number|\bno\b|#|\bid\b|card|account|check|zip|postal|code|reference|phone)/i;
/** Words that say which way money went. */
const DIRECTION =
  /^(?:d|c|in|out|[-+])$|(?:^|[^a-z])(debit|dr|credit|cr|withdrawal|deposit|purchase|sale|charge|fee|interest|expense|payment|refund|return|income)s?(?![a-z])/i;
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

const names = (columns: readonly Column[]) =>
  columns.map(({ name }) => name).filter(Boolean);

/** The name of the only column there is, if it passes. */
const only = (
  columns: readonly Column[],
  test: (column: Column) => boolean = () => true,
) => (columns.length === 1 && test(columns[0]) ? columns[0].name : "");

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
            !NOT_A_RIVAL.test(name) &&
            values.some((value) => readAmount(value)),
        ),
    ({ name, values }) =>
      !NOT_AMOUNT.test(name) &&
      most(values, (value) => readAmount(value)) &&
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

  return { date, amount, merchant, format: suggestFormat(file, date) };
}

/** The different words in a column that say which way money went. */
function wordsIn(file: CsvFile, at: number) {
  const found = file.rows.flatMap((cells) => {
    const match = DIRECTION.exec(cells[at] ?? "");
    return match ? (match[1] ?? match[0]).toLowerCase() : [];
  });
  return [...new Set(found)];
}

const isMoneyIn = (word: string) =>
  /^(cr|credit|deposit|payment|refund|return|income)$/.test(word);

/**
 * What a plain amount means, with the reason for the owner to judge. Where no amount is
 * negative, the name comes back instead of a column that may tell money in from money
 * out, because then one choice for all rows is likely to be wrong for some.
 */
export function suggestSign(
  file: CsvFile,
  column: string,
  kind: AccountKind,
): SignSuggestion | string | null {
  // Half of the amounts, as in a "Credit" column, can need the opposite of the rest.
  if (!column || NOT_AMOUNT.test(column)) return null;
  const values = valuesOf(file, column);
  if (!most(values, (value) => readAmount(value))) return null;
  const amounts = values.flatMap((value) => readAmount(value) ?? []);
  const isMinus = (amount: string) => amount.startsWith("-");
  if (!amounts.some(isMinus)) {
    let unclear = false;
    for (const [at, name] of file.header.entries()) {
      const found = wordsIn(file, at);
      // A merchant's name can hold any of them, such as a late fee or a payment.
      if (NAMES_MERCHANT.test(name)) unclear ||= found.some(isMoneyIn);
      else if (found.length > 1 && name) return name;
      else unclear ||= found.length > 0;
    }
    if (unclear) return null;
  }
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
