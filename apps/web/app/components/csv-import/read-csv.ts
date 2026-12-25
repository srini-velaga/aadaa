export const MAX_BYTES = 1_000_000;

export type CsvStart = {
  /** Every name once, without empty ones. */
  columns: string[];
  /** The first row's value in each column. */
  example: Readonly<Record<string, string>>;
};

/**
 * Reads the first rows that are not blank, by the rules of the API's reader. It stops
 * at a row whose quotes are wrong. The API checks the whole file and explains it.
 */
export function readRows(text: string, limit: number): string[][] {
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
          if (end < 0) return rows;
          cell += text.slice(at + 1, end);
          at = end + 1;
          if (text[at] !== '"') break;
          cell += '"';
        }
        if (at < text.length && !",\r\n".includes(text[at])) return rows;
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
  return rows;
}

/** The columns to choose from, or why the file can't be used. */
export function readStart(content: Uint8Array): CsvStart | string {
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
  const [header, first] = readRows(text, 2);
  const names = (header ?? []).map((name) => name.trim());
  const columns = [...new Set(names)].filter(Boolean);
  if (!columns.length)
    return "This file has no column names in its first row, so its columns can’t be told apart.";
  const example = Object.fromEntries(
    columns.map((name) => [name, first?.[names.indexOf(name)]?.trim() ?? ""]),
  );
  return { columns, example };
}
