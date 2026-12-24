export type SampleFile = {
  name: string;
  columns: string[];
  rows: Record<string, string>[];
};
export type Transaction = { date: string; amount: string; merchant: string };
export const fields = ["Date", "Amount", "Merchant"] as const;
export type Mapping = Record<(typeof fields)[number], string> & {
  format: string;
  direction: string;
};
export type Decisions = Record<number, "import" | "skip">;

export function mappingErrors(mapping: Mapping) {
  const errors: Partial<Mapping> = {};
  for (const field of fields) {
    if (!mapping[field]) errors[field] = "Choose a column.";
    else if (
      fields.some(
        (other) => other !== field && mapping[other] === mapping[field],
      )
    )
      errors[field] = "Use a different column for each field.";
  }
  if (!mapping.format) errors.format = "Choose a date format.";
  if (!mapping.direction) errors.direction = "Choose money in or money out.";
  return errors;
}

function validDate(date: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return false;
  const [year, month, day] = date.split("-").map(Number);
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0);
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  return year > 0 && day > 0 && day <= days[month - 1];
}

function plainDate(raw: string, format: string) {
  if (format === "YYYY-MM-DD") return validDate(raw) ? raw : null;
  const match = /^(\d{2})\/(\d{2})\/(\d{2}|\d{4})$/.exec(raw);
  if (!match || raw.length !== format.length) return null;
  const [, month, day, year] = match;
  const date = [year.length === 2 ? "20" + year : year, month, day].join("-");
  return validDate(date) ? date : null;
}

function signedAmount(raw: string, reverse: boolean) {
  if (!/^[-+]?\d+(\.\d+)?$/.test(raw)) return null;
  const digits = raw.replace(/^[-+]/, "");
  if (!/[1-9]/.test(digits)) return digits;
  return raw.startsWith("-") !== reverse ? "-" + digits : digits;
}

function matchKey({ date, amount }: Transaction) {
  const [whole, fraction = ""] = amount.replace(/^\+/, "").split(".");
  const value =
    whole.replace(/^(-?)0+(?=\d)/, "$1") + "." + fraction.replace(/0+$/, "");
  return JSON.stringify([date, value === "-0." ? "0." : value]);
}

function exactKey(item: Transaction) {
  // Fold each character separately so final sigma and expanded letters compare alike.
  const name = Array.from(item.merchant.trim().replace(/\s+/gu, " "), (char) =>
    char === "ı" ? char : char.toLowerCase().toUpperCase(),
  ).join("");
  return JSON.stringify([matchKey(item), name]);
}

export type Row = Transaction & {
  line: number;
  error?: string;
  duplicate?: Transaction;
  earlierLine?: number;
};

function group(items: Transaction[], key: (item: Transaction) => string) {
  const groups = new Map<string, Transaction[]>();
  for (const item of items) {
    const id = key(item);
    const bucket = groups.get(id);
    if (bucket) bucket.push(item);
    else groups.set(id, [item]);
  }
  return groups;
}

export function reviewRows(
  file: SampleFile,
  mapping: Mapping,
  existing: Transaction[],
) {
  const exact = group(existing, exactKey);
  const rows: Row[] = file.rows.map((cells, index) => {
    const line = index + 2;
    const date = plainDate(cells[mapping.Date], mapping.format);
    const amount = signedAmount(
      cells[mapping.Amount],
      mapping.direction === "Money out",
    );
    const merchant = cells[mapping.Merchant];
    const error = !date
      ? "Invalid date."
      : amount === null
        ? "Invalid amount."
        : !merchant?.trim()
          ? "Missing merchant."
          : undefined;
    const transaction = {
      date: date ?? cells[mapping.Date],
      amount: amount ?? cells[mapping.Amount],
      merchant,
    };
    const duplicate = error
      ? undefined
      : exact.get(exactKey(transaction))?.pop();
    return { ...transaction, line, error, duplicate };
  });

  // Reserve exact matches across the entire file before allowing other names.
  const similar = group([...exact.values()].flat(), matchKey);
  const firstLine = new Map<string, number>();
  for (const row of rows) {
    if (row.error) continue;
    const key = exactKey(row);
    const earlier = firstLine.get(key);
    if (!earlier) firstLine.set(key, row.line);
    row.duplicate ??= similar.get(matchKey(row))?.pop();
    if (!row.duplicate) row.earlierLine = earlier;
  }
  return rows;
}

export function selection(
  rows: Row[],
  decisions: Decisions,
  reviewAgain: number[] = [],
) {
  for (const row of rows) {
    if (row.error && decisions[row.line] !== "skip") return null;
    if (
      (row.duplicate || row.earlierLine || reviewAgain.includes(row.line)) &&
      !decisions[row.line]
    )
      return null;
  }
  return rows.filter((row) => decisions[row.line] !== "skip");
}
