import { isDate, readAmount } from "./read-values";

export const MAX_BYTES = 1_000_000;

/** The API refuses a file with more rows than this below its column names. */
const MAX_ROWS = 5_000;

export type CsvFile = {
  /** Every name that can be chosen: not empty, and above one column only. */
  columns: string[];
  /** Names above more than one column. */
  doubled: string[];
  /** How many columns have values but no name. */
  unnamed: number;
  header: string[];
  /** Whether every complete row is equally long, as when a bank ends each with a comma. */
  spare: boolean;
  /** The values below the column names, trimmed. */
  rows: string[][];
  /** Whether it was read to its end. Wrong quotes stop it, so that nothing is misread. */
  complete: boolean;
};

/** Whether a row has a value for each name. Spare commas count only if all rows have them. */
export const fits = (
  cells: readonly string[],
  { header, spare }: Pick<CsvFile, "header" | "spare">,
) =>
  cells.length === header.length ||
  (spare &&
    cells.length > header.length &&
    !cells.slice(header.length).some(Boolean));

/**
 * Reads the first rows that are not blank, by the rules of the API's reader. It stops
 * at a row whose quotes are wrong. The API checks the whole file and explains it.
 */
export function readRows(
  text: string,
  limit: number,
): { rows: string[][]; complete: boolean } {
  const rows: string[][] = [];
  let at = 0;
  while (at < text.length && rows.length < limit) {
    const cells: string[] = [];
    let open = true;
    while (open) {
      let cell: string;
      if (text[at] === '"') {
        cell = "";
        for (;;) {
          const end = text.indexOf('"', at + 1);
          if (end < 0) return { rows, complete: false };
          cell += text.slice(at + 1, end);
          at = end + 1;
          if (text[at] !== '"') break;
          cell += '"';
        }
        if (at < text.length && !",\r\n".includes(text[at]))
          return { rows, complete: false };
      } else {
        const start = at;
        while (at < text.length && !",\r\n".includes(text[at])) at += 1;
        cell = text.slice(start, at);
      }
      cells.push(cell);
      open = text[at] === ",";
      if (open) at += 1;
    }
    at += text.startsWith("\r\n", at) ? 2 : 1;
    if (cells.some((cell) => cell.trim())) rows.push(cells);
  }
  return { rows, complete: true };
}

/** The file with the columns to choose from, or why it can't be used. */
export function readCsv(content: Uint8Array): CsvFile | string {
  if (content.byteLength > MAX_BYTES)
    return "This file is larger than 1 MB. Export a shorter period and try again.";
  let text: string;
  try {
    // Drops a byte order mark, as the API does.
    text = new TextDecoder("utf-8", { fatal: true }).decode(content);
  } catch {
    text = "\0";
  }
  if (text.includes("\0"))
    return "This is not a CSV file in UTF-8 text. Export it from your bank as CSV, not as Excel or PDF.";
  const { rows: all, complete } = readRows(text, MAX_ROWS + 2);
  const [header = [], ...rows] = all.map((cells) =>
    cells.map((cell) => cell.trim()),
  );
  // The account can still change, so an amount in any currency counts.
  const isAmount = (name: string) =>
    readAmount(name, "USD") || readAmount(name, "KWD");
  if (header.some(isDate) && header.some(isAmount))
    return "The first row of this file is a transaction, not column names. Add a row above it with a name for each column, such as Date, Amount and Merchant, and choose the file again.";
  const names = [...new Set(header)].filter(Boolean);
  if (!names.length)
    return "This file has no column names in its first row, so its columns can’t be told apart.";
  const isDoubled = (name: string) =>
    header.indexOf(name) !== header.lastIndexOf(name);
  return {
    columns: names.filter((name) => !isDoubled(name)),
    doubled: names.filter(isDoubled),
    unnamed: header.filter(
      (name, at) => !name && rows.some((cells) => cells[at]),
    ).length,
    header,
    spare:
      new Set(
        rows
          .map((cells) => cells.length)
          .filter((length) => length >= header.length),
      ).size === 1,
    rows,
    complete,
  };
}
