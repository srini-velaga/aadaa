import type { ImportPreview } from "./csv-import.types";

export type Decision = "keep" | "skip";
/** By the first line of each row. */
export type Decisions = Readonly<Record<number, Decision>>;

export type PreviewRow = ImportPreview["rows"][number];
export type RejectedRow = ImportPreview["rejected"][number];

/** Every row that can be read, by what the owner has to do about it. */
export function sortRows({ rows }: ImportPreview) {
  return {
    duplicates: rows.filter((row) => row.possible_duplicate),
    joined: rows.filter((row) => row.needs_choice && !row.possible_duplicate),
    ready: rows.filter((row) => !row.needs_choice),
  };
}

function openRows({ rows, rejected }: ImportPreview) {
  return [...rejected, ...rows.filter((row) => row.needs_choice)];
}

/** What to send, and how many rows still wait for a decision. */
export function readDecisions(preview: ImportPreview, decisions: Decisions) {
  const lines = openRows(preview).map(({ line }) => line);
  const chosen = (decision: Decision) =>
    lines.filter((line) => decisions[line] === decision);
  const skip_lines = chosen("skip");
  const keep_lines = chosen("keep");
  return {
    choices: { skip_lines, keep_lines },
    left: lines.length - skip_lines.length - keep_lines.length,
    // Rejected lines are among the skipped ones, but never among the rows.
    adding: preview.rows.filter(({ line }) => decisions[line] !== "skip")
      .length,
  };
}

/** Keeps a decision when the same file is checked again and its row reads the same. */
export function carryOver(
  before: ImportPreview,
  after: ImportPreview,
  decisions: Decisions,
): Decisions {
  const old = new Map(
    openRows(before).map((row) => [row.line, JSON.stringify(row)]),
  );
  return Object.fromEntries(
    openRows(after)
      .filter(
        (row) =>
          decisions[row.line] && old.get(row.line) === JSON.stringify(row),
      )
      .map(({ line }) => [line, decisions[line]]),
  );
}
