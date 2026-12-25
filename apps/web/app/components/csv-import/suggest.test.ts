import { describe, expect, it } from "vitest";
import * as files from "./bank-files.fixtures";
import { readCsv, type CsvFile } from "./read-csv";
import {
  formatOf,
  isAccepted,
  isCutOff,
  readAmount,
  readDate,
} from "./read-values";
import { isUneven, suggest, suggestFormat, suggestSign } from "./suggest";

const read = (text: string) =>
  readCsv(new TextEncoder().encode(text)) as CsvFile;
const NOTHING = { date: "", amount: "", merchant: "", format: "" };
const US = "MM/DD/YYYY";

describe("suggesting the columns of a bank's file", () => {
  it.each([
    ["CHASE_CARD", "Post Date", "Amount", "Description", US],
    ["CHASE_CHECKING", "Posting Date", "Amount", "Description", US],
    ["DISCOVER", "Post Date", "Amount", "Description", US],
    ["AMEX", "Date", "Amount", "Description", US],
    ["APPLE_CARD", "Clearing Date", "Amount (USD)", "Merchant", US],
    ["BANK_OF_AMERICA_CARD", "Posted Date", "Amount", "Payee", US],
    ["BANK_OF_AMERICA_CHECKING", "", "", "", ""],
    ["CAPITAL_ONE_CARD", "Posted Date", "", "Description", "YYYY-MM-DD"],
    ["BALANCE_BESIDE_TWO_AMOUNTS", "Date", "", "Description", US],
    [
      "SIGN_IN_ANOTHER_COLUMN",
      "Transaction Date",
      "Transaction Amount",
      "Transaction Description",
      "MM/DD/YY",
    ],
  ] as const)("reads %s", (name, date, amount, merchant, format) => {
    const file = read(files[name]);
    expect(file.complete).toBe(true);
    expect(suggest(file)).toEqual({ date, amount, merchant, format });
  });

  it("says when most rows don't line up with the names", () => {
    expect(isUneven(read(files.BANK_OF_AMERICA_CHECKING))).toBe(true);
    expect(isUneven(read(files.CHASE_CHECKING))).toBe(false);
  });

  it("goes by the values where the names say nothing", () => {
    expect(
      suggest(
        read(
          "A,B,C,D No.\n03/01/26,Oak,1.50,7\n03/02/26,Birch,2,8\n03/03/26,Fern,3,9",
        ),
      ),
    ).toEqual({ date: "A", amount: "C", merchant: "B", format: "MM/DD/YY" });
  });

  it("leaves what is not clear empty", () => {
    // Nothing to go by, two that fit equally, and names that the values don't bear out.
    for (const text of [
      "Date,Amount,Description",
      "Day one,Day two,Paid,Due,One,Two\n2026-03-01,2026-03-01,1.50,2.50,Oak,Fir\n2026-03-02,2026-03-02,1.50,2.50,Ash,Elm\n2026-03-03,2026-03-03,3.50,4.50,Yew,Box",
      "Date,Amount,Merchant\nMarch 1,free,7",
    ])
      expect(suggest(read(text))).toEqual(NOTHING);
    for (const name of ["Debit Amount", "Running Bal.", "EndingBalance"])
      expect(suggest(read(`Date,${name}\n2026-03-01,1.50`)).amount).toBe("");
  });

  it("does not take what is left when the right column can't be chosen", () => {
    const row = "03/0%/2026,03/0%/2026,Oak %,Fir %,Yew %,%.50,%.50,%.10";
    const rows = ["1", "2", "3"].map((day) => row.replaceAll("%", day));
    const names = "Date,Date,Name,Name,Notes,Amount,Amount,Total";
    expect(suggest(read([names, ...rows].join("\n")))).toEqual(NOTHING);
    // The amounts themselves are in the other columns, also with few or whole values.
    for (const text of [
      "Withdrawal,Deposit,Left\n40,,925.25\n60,,865.25\n,9,874.25",
      "Withdrawals,Deposits,Total Amount\n40.50,,925.25\n60,,865.25\n,9,874.25",
      "Debit,Credit,Available Amount\n40,,925.25\n60,,865.25\n,9,874.25",
      "Amount,Amount,Net Amount\n40,,925.25\n60,,865.25\n,9,874.25",
      "Amount,Rewards Amount\n40.50 USD,1.25\n60.00 USD,1.50",
      "Money,Got\n1.50,\n2.50,\n,9.50",
      "DR Amount,CR Amount\n40.50,\n60.00,\n,9.00",
      "Transaction Amount,Billing Amount\n75.50,80.10\n9.00,9.55",
      "Transaction Amount,Account Amount\n75.50,80.10\n9.00,9.55",
    ])
      expect(suggest(read(text)).amount).toBe("");
  });

  it("prefers a date that no row lacks", () => {
    const text =
      "Transaction Date,Post Date\n2026-03-01,2026-03-02\n2026-03-02,2026-03-03\n2026-03-03,";
    expect(suggest(read(text)).date).toBe("Transaction Date");
  });
});

describe("suggesting the date format", () => {
  const format = (...dates: string[]) =>
    suggestFormat(read(["Date", ...dates].join("\n")), "Date");

  it("needs every date to fit the same one", () => {
    expect(format("3/1/2026", "03/02/2026", "Total")).toBe(US);
    expect(format("03/01/2026", "2026-03-02")).toBe("");
    expect(format("03/01/2026", "03/02/26")).toBe("");
    expect(format("03/01/2026", "25/03/2026")).toBe("");
    expect(format("03/01/2026", "02/30/2026")).toBe("");
    expect(format("Total")).toBe("");
  });

  it("needs the whole file to be read", () => {
    const file = read('Date,Name\n03/01/2026,Oak\n03/02/2026,"Fir"x\n');
    expect(suggestFormat(file, "Date")).toBe("");
  });
});

describe("suggesting the sign", () => {
  const sign = (text: string, kind: Parameters<typeof suggestSign>[2]) => {
    const file = read(text);
    return suggestSign(file, suggest(file).amount, kind);
  };

  it("gives its reason", () => {
    for (const text of [files.DISCOVER, files.AMEX, files.APPLE_CARD])
      expect(sign(text, "credit_card")).toEqual({
        positive: "money_out",
        reason: "Most amounts are positive, and this is a card.",
      });
    for (const text of [files.CHASE_CARD, files.BANK_OF_AMERICA_CARD])
      expect(sign(text, "credit_card")).toEqual({
        positive: "money_in",
        reason: "Most amounts are negative, and this is a card.",
      });
    expect(sign(files.CHASE_CHECKING, "checking")).toMatchObject({
      positive: "money_in",
      reason: expect.stringContaining("a checking account"),
    });
  });

  it("gives none for a column that holds one way only", () => {
    const file = read(files.CAPITAL_ONE_CARD);
    for (const column of ["Debit", "Credit"])
      expect(suggestSign(file, column, "credit_card")).toBeNull();
    const refunds = read("Date,Refunds\n2026-03-01,9.00");
    expect(suggestSign(refunds, "Refunds", "credit_card")).toBeNull();
  });

  it("reads no more into a merchant's name than it says", () => {
    const text = (...merchants: string[]) =>
      ["Date,Amount,Description,Way", ...merchants].join("\n2026-03-01,9.00,");
    const both = ["Debit card - Oak,Debit", "Deposit from Fir,Credit"];
    expect(sign(text(...both), "checking")).toBe("Way");
    const fees = ["LATE FEE,", "INTEREST CHARGE ON PURCHASES,", "OAK,"];
    expect(sign(text(...fees), "credit_card")).toMatchObject({
      positive: "money_out",
    });
    expect(
      sign(text("OAK,", "FIR,", "ONLINE PAYMENT,"), "credit_card"),
    ).toBeNull();
  });

  it("gives none when most amounts can't be read", () => {
    const file = read("Amount\n75.00-\n250.00\n5.00-");
    expect(suggestSign(file, "Amount", "credit_card")).toBeNull();
  });

  it("gives none where either could be right", () => {
    expect(sign(files.DISCOVER, "checking")).toBeNull();
    expect(sign(files.CHASE_CARD, "savings")).toBeNull();
    expect(sign(files.CAPITAL_ONE_CARD, "credit_card")).toBeNull();
    expect(
      sign("Date,Amount\n2026-03-01,1.00\n2026-03-02,-1.00", "credit_card"),
    ).toBeNull();
  });

  it("names a column that may tell money in from money out", () => {
    for (const kind of ["checking", "credit_card"] as const)
      expect(sign(files.SIGN_IN_ANOTHER_COLUMN, kind)).toBe("Transaction Type");
    for (const types of [
      ["Purchase", "Payment", "Adjustment"],
      ["Purchases", "Payments", ""],
      ["Debit", "Credit", "Pending"],
      ["CARD_SALE", "ONLINE PAYMENT", "Sale"],
      ["+", "-", "+"],
      ["D", "C", "D"],
    ]) {
      const rows = types.map((type) => `2026-03-01,1.00,Sale,${type}`);
      const text = ["Date,Amount,Kind,Way", ...rows].join("\n");
      expect(sign(text, "credit_card")).toBe("Way");
    }
    // Without a name of its own it can't be called by one.
    const unnamed =
      "Date,Amount,\n2026-03-01,1.00,DR\n2026-03-02,2.00,CR\n2026-03-03,3.00,DR";
    expect(sign(unnamed, "credit_card")).toBeNull();
    // With one word throughout, the rows could all be payments or all purchases.
    expect(
      sign("Date,Amount,Type\n2026-03-01,1.00,Credit", "credit_card"),
    ).toBeNull();
  });
});

describe("reading single values as the API does", () => {
  it("reads dates in the three formats", () => {
    expect(readDate("3/1/26", "MM/DD/YY")).toBe("2026-03-01");
    expect(readDate("3/1/26", "MM/DD/YYYY")).toBeNull();
    expect(readDate("2024-02-29", "YYYY-MM-DD")).toBe("2024-02-29");
    expect(readDate("2026-02-29", "YYYY-MM-DD")).toBeNull();
    expect(formatOf("2026-3-1")).toBeNull();
    expect(["1899-12-31", "1900-01-01", "2999-01-01"].map(isAccepted)).toEqual([
      false,
      true,
      false,
    ]);
  });

  it.each([
    ["75.00", "75.00"],
    ["-$1,234.5", "-1234.5"],
    ["$-3", "-3"],
    ["(4.50)", "-4.50"],
    ["\u22122", "-2"],
    ["+.5", "0.5"],
    ["(-4)", null],
    ["1.234", null],
    ["0.00", null],
    ["1,23", null],
    ["", null],
    ["12 USD", null],
  ])("reads the amount %s", (text, amount) => {
    expect(readAmount(text)).toBe(amount);
  });

  it("finds an amount without quotes that a comma cut off", () => {
    expect(isCutOff(["2", "500.00"])).toBe(true);
    expect(isCutOff(["-$2", "500", ""])).toBe(true);
    expect(isCutOff(["2,500.00", "100"])).toBe(false);
    expect(isCutOff(["2.00", "500"])).toBe(false);
    expect(isCutOff(["2", "Oak"])).toBe(false);
  });

  it("turns the amount around and minds the currency", () => {
    expect(readAmount("75.00", "money_out")).toBe("-75.00");
    expect(readAmount("(75.00)", "money_out")).toBe("75.00");
    expect(readAmount("$5", "money_in", "EUR")).toBeNull();
    expect(readAmount("5.5", "money_in", "JPY")).toBeNull();
  });
});
