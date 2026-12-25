import { describe, expect, it } from "vitest";
import type { ImportPreview } from "./csv-import.types";
import { WELLS_FARGO } from "./bank-files.fixtures";
import { MAX_BYTES, readCsv, readRows } from "./read-csv";
import { carryOver, readDecisions, sortRows } from "./review";

const bytes = (text: string) => new TextEncoder().encode(text);

describe("reading the start of a file", () => {
  it("follows quotes, line ends and blank rows as the API does", () => {
    const text =
      'Date,"Name, full",Note\r\n\r\n , ,\n1,"a ""b""\nc",5" pipe\r2,x,';
    expect(readRows(text, 9)).toEqual({
      rows: [
        ["Date", "Name, full", "Note"],
        ["1", 'a "b"\nc', '5" pipe'],
        ["2", "x", ""],
      ],
      complete: true,
    });
    expect(readRows(text, 1).rows).toHaveLength(1);
  });

  it("stops at a row whose quotes are wrong", () => {
    const start = { rows: [["A", "B"]], complete: false };
    expect(readRows('A,B\n1,"open\n2,3', 9)).toEqual(start);
    expect(readRows('A,B\n"1"x,2\n3,4', 9)).toEqual(start);
  });

  it("offers only names that stand above one column", () => {
    expect(
      readCsv(bytes("\ufeffPosted , Value,,Value,\n03/01, 1,9,2,\n")),
    ).toEqual({
      columns: ["Posted"],
      doubled: ["Value"],
      // The last column is a spare comma.
      unnamed: 1,
      header: ["Posted", "Value", "", "Value", ""],
      spare: true,
      rows: [["03/01", "1", "9", "2", ""]],
      complete: true,
    });
  });

  it("explains a file that can't be used", () => {
    expect(readCsv(bytes(""))).toMatch("no column names");
    expect(readCsv(bytes("\n,,\n"))).toMatch("no column names");
    expect(readCsv(new Uint8Array([65, 0xff, 0xfe]))).toMatch("UTF-8");
    expect(readCsv(bytes("A,\0"))).toMatch("UTF-8");
    expect(readCsv(new Uint8Array(MAX_BYTES + 1))).toMatch("larger than 1 MB");
    expect(readCsv(bytes(WELLS_FARGO))).toMatch("not column names");
  });
});

const row = {
  last_line: 2,
  posted_on: "2026-03-01",
  amount: "-9007199254740993.01",
  merchant: "Birch",
  possible_duplicate: null,
  needs_choice: false,
};
const saved = { transaction_id: "t1", line: null, merchant: "Birch Books" };
const preview = {
  id: "p1",
  account_id: "a1",
  file_name: "March.csv",
  currency: "USD",
  expires_at: "2026-03-02T00:00:00Z",
  money_in: "0",
  money_out: "0",
  rows: [
    { ...row, line: 2 },
    { ...row, line: 3, needs_choice: true, possible_duplicate: saved },
    { ...row, line: 4, last_line: 5, needs_choice: true },
  ],
  rejected: [{ line: 6, last_line: 6, reasons: ["The amount is zero"] }],
} satisfies ImportPreview;

describe("deciding on rows", () => {
  it("sorts each row into one group", () => {
    const { duplicates, joined, ready } = sortRows(preview);
    const lines = [duplicates, joined, ready].map((rows) =>
      rows.map(({ line }) => line),
    );
    expect(lines).toEqual([[3], [4], [2]]);
  });

  it("counts what is left and sends only lines that need a decision", () => {
    expect(readDecisions(preview, {})).toMatchObject({ left: 3, adding: 3 });
    expect(
      readDecisions(preview, { 3: "keep", 4: "skip", 6: "skip", 9: "keep" }),
    ).toEqual({
      choices: { skip_lines: [6, 4], keep_lines: [3] },
      left: 0,
      adding: 2,
    });
  });

  it("asks again about a row that no longer reads the same", () => {
    const decisions = { 3: "keep", 4: "keep", 6: "skip" } as const;
    expect(carryOver(preview, preview, decisions)).toEqual(decisions);
    const other = { ...saved, transaction_id: "t2" };
    const after = {
      ...preview,
      rows: [
        { ...preview.rows[0], needs_choice: true, possible_duplicate: saved },
        { ...preview.rows[1], possible_duplicate: other },
        preview.rows[2],
      ],
    };
    expect(carryOver(preview, after, decisions)).toEqual({
      4: "keep",
      6: "skip",
    });
  });
});
