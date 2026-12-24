import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { CsvImport } from "./csv-import";
import { mappingErrors, reviewRows, selection } from "./csv-import.validation";

const mapping = {
  Date: "Posted",
  Amount: "Value",
  Merchant: "Payee",
  format: "YYYY-MM-DD",
  direction: "Money in",
};
const existing = {
  date: "2024-02-29",
  amount: "-9007199254740993.01",
  merchant: "Birch",
};
const file = {
  name: "sample.csv",
  columns: ["Posted", "Value", "Payee"],
  rows: [
    { Posted: existing.date, Value: existing.amount, Payee: "Birch" },
    { Posted: "2025-02-29", Value: "5.00", Payee: "Fern" },
    { Posted: "2025-03-01", Value: "", Payee: "Oak" },
    { Posted: "2025-03-02", Value: "10.00", Payee: "Pine" },
  ],
};
describe("CSV import", () => {
  function purchases(...names: string[]) {
    return {
      ...file,
      rows: names.map((Payee) => ({ ...file.rows[0], Payee })),
    };
  }
  it("uses a stored transaction once even when merchant names differ", () => {
    const rows = reviewRows(purchases("Oak", "Fern"), mapping, [existing]);
    expect(rows[0].duplicate).toEqual(existing);
    expect(rows[1].duplicate).toBeUndefined();
    expect(rows[1].earlierLine).toBeUndefined();
    expect(
      reviewRows(purchases("Oak"), mapping, [
        { ...existing, date: "2024-02-28" },
      ])[0].duplicate,
    ).toBeUndefined();
  });
  it("reserves exact matches first after folding merchant case and whitespace", () => {
    const stored = { ...existing, merchant: "Straße Market" };
    const rows = reviewRows(
      purchases("Other", " STRASSE  market ", "Straße Market"),
      mapping,
      [stored],
    );
    expect(rows[0].duplicate).toBeUndefined();
    expect(rows[1].duplicate).toEqual(stored);
    expect(rows[2].duplicate).toBeUndefined();
    expect(rows[2].earlierLine).toBe(3);
  });
  it("uses remaining stored matches before reporting the first repeated line", () => {
    const other = { ...existing, merchant: "Other" };
    const rows = reviewRows(purchases("Birch", "birch", "Birch"), mapping, [
      existing,
      other,
    ]);
    expect(rows[1].duplicate).toEqual(other);
    expect(rows[1].earlierLine).toBeUndefined();
    expect(rows[2].earlierLine).toBe(2);
  });
  it("matches exact decimal values across signs and precision", () => {
    for (const [raw, stored] of [
      ["-6.750", "-6.75"],
      ["+250.00", "250.00"],
      ["-0.00", "0"],
      ["09007199254740993.010", "9007199254740993.01"],
    ]) {
      const item = { ...existing, amount: stored };
      const sample = { ...file, rows: [{ ...file.rows[0], Value: raw }] };
      expect(reviewRows(sample, mapping, [item])[0].duplicate).toEqual(item);
    }
    expect(
      reviewRows(file, mapping, [
        { ...existing, amount: "-9007199254740993.02" },
      ])[0].duplicate,
    ).toBeUndefined();
  });
  it("reads only the chosen date format and reverses signs except zero", () => {
    const sample = {
      ...file,
      rows: ["12.40", "-5.00", "-0.00", "+12.400"].map((Value) => ({
        Posted: "02/29/24",
        Value,
        Payee: "Oak",
      })),
    };
    const us = { ...mapping, format: "MM/DD/YY", direction: "Money out" };
    const rows = reviewRows(sample, us, []);
    expect(rows[0].date).toBe("2024-02-29");
    expect(rows.map((row) => row.amount)).toEqual([
      "-12.40",
      "5.00",
      "0.00",
      "-12.400",
    ]);
    expect(rows[3].earlierLine).toBe(2);
    expect(selection(rows, {})).toBeNull();
    expect(
      reviewRows(sample, { ...us, format: "MM/DD/YYYY" }, [])[0].error,
    ).toBe("Invalid date.");
    expect(reviewRows(file, us, [])[0].error).toBe("Invalid date.");
  });
  it("offers only synthetic choices and waits for both selections", () => {
    const html = renderToStaticMarkup(
      <CsvImport
        files={[file]}
        accounts={[{ name: "Checking", existing: [] }]}
        onImport={vi.fn()}
      />,
    );
    expect(html).toContain("sample.csv");
    expect(html).toContain("Checking");
    expect(html).not.toContain("<input");
    expect(html).toMatch(/<button[^>]*disabled/);
  });
  it("explains each missing or reused column", () => {
    expect(mappingErrors({ ...mapping, Date: "", Amount: "Payee" })).toEqual({
      Date: "Choose a column.",
      Amount: "Use a different column for each field.",
      Merchant: "Use a different column for each field.",
    });
    expect(mappingErrors(mapping)).toEqual({});
  });
  it("uses mapped cells and preserves exact values and source lines", () => {
    const rows = reviewRows(file, mapping, [existing]);
    expect(rows[0]).toMatchObject({
      ...existing,
      line: 2,
      duplicate: existing,
    });
    expect(rows[1]).toMatchObject({ line: 3, error: "Invalid date." });
    expect(rows[2]).toMatchObject({ line: 4, error: "Invalid amount." });
    expect(
      reviewRows(file, { ...mapping, Merchant: "Value" }, [])[0].merchant,
    ).toBe(existing.amount);
  });
  it("requires each decision and includes identical purchases only by choice", () => {
    const rows = reviewRows(file, mapping, [existing]);
    expect(selection(rows, { 2: "import", 3: "skip" })).toBeNull();
    expect(selection(rows, { 3: "skip", 4: "skip" })).toBeNull();
    expect(selection(rows, { 2: "import", 3: "skip", 4: "skip" })).toEqual([
      rows[0],
      rows[3],
    ]);
    expect(selection(rows, { 2: "skip", 3: "skip", 4: "skip" })).toEqual([
      rows[3],
    ]);
  });
});
