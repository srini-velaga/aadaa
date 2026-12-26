import { describe, expect, it } from "vitest";
import * as files from "./bank-files.fixtures";
import type { AccountKind } from "./csv-import.types";
import { readCsv, type CsvFile } from "./read-csv";
import {
  formatOf,
  isAccepted,
  isCutOff,
  readAmount,
  readDate,
  readMerchant,
  readOneOfTwo,
} from "./read-values";
import * as suggestions from "./suggest";

const { isUneven, suggestFormat, suggestSign } = suggestions;
const suggest = (file: CsvFile, currency = "USD") =>
  suggestions.suggest(file, currency);
const read = (text: string) =>
  readCsv(new TextEncoder().encode(text)) as CsvFile;
const ONE = { layout: "one", out: "", in: "" };
const NOTHING = { date: "", amount: "", merchant: "", format: "", ...ONE };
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
    expect(suggest(file)).toMatchObject({ date, amount, merchant, format });
    // Only these two have a column each for money out and money in.
    const two = {
      CAPITAL_ONE_CARD: { layout: "two", out: "Debit", in: "Credit" },
      BALANCE_BESIDE_TWO_AMOUNTS: {
        layout: "two",
        out: "Withdrawal",
        in: "Deposit",
      },
    };
    expect(suggest(file)).toMatchObject(
      name in two ? two[name as keyof typeof two] : ONE,
    );
  });

  it("reads the CSV that Transactions saves", () => {
    const header =
      '"date","account","merchant","amount","currency","category","status","left_out_of_totals"';
    const row = (day: number, merchant: string, amount: string) =>
      `"2026-03-0${day}","Synthetic checking","${merchant}","${amount}","USD","dining","posted",""`;
    const file = read(
      `\ufeff${[header, row(3, "'=Birch", "-4.50"), row(2, "Oak", "12.00"), row(1, "Fern", "-3.25")].join("\r\n")}\r\n`,
    );
    expect(suggest(file)).toMatchObject({
      date: "date",
      amount: "amount",
      merchant: "merchant",
      format: "YYYY-MM-DD",
    });
    expect(readMerchant("'=Birch;'+1")).toBe("=Birch;+1");
    expect(readMerchant(" 'Oak'  and Fern's ")).toBe("'Oak' and Fern's");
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
    ).toMatchObject({
      date: "A",
      amount: "C",
      merchant: "B",
      format: "MM/DD/YY",
    });
  });

  it("reads amounts in the currency of the account", () => {
    const file = read(
      "Date,Amount,Merchant\n2026-03-01,1.125,Oak\n2026-03-02,2.250,Fern",
    );
    expect(suggest(file, "KWD").amount).toBe("Amount");
    expect(suggest(file, "USD").amount).toBe("");
  });

  it("minds other numbers that can't be read as amounts", () => {
    for (const value of [
      "$75.00",
      "75.00 USD",
      "75.125",
      "€75,00",
      "(75.00 €)",
      "US$75.00",
      "75.00CR",
      "75.00 Cr",
      "usd75.00",
      "Rs. 75.00",
      "1’075.00",
      "75.00*",
    ]) {
      const row = `2026-03-01,"${value}",Oak,0.75`;
      const file = read(`Date,Value,Merchant,Cashback\n${row}\n${row}`);
      expect(suggest(file, "EUR")).toMatchObject({ date: "Date", amount: "" });
    }
  });

  it("suggests no amount in another currency", () => {
    const apple = read(files.APPLE_CARD);
    expect(suggest(apple, "USD").amount).toBe("Amount (USD)");
    expect(suggest(apple, "EUR").amount).toBe("");
    expect(suggest(read("Amount ($)\n1.50"), "EUR").amount).toBe("");
    expect(suggest(read("Amount ($)\n1.50"), "CAD").amount).toBe("Amount ($)");
    const beside = read("Amount,Currency\n1.50,USD\n2.50,EUR\n3.50,");
    expect(suggest(beside, "USD").amount).toBe("");
    const all = read("Amount,Currency\n1.50,USD\n2.50,usd\n3.50,");
    expect(suggest(all, "USD").amount).toBe("Amount");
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
      "Checks,Additions,Balance\n40.50,,925.25\n,60.00,865.25\n,9.10,874.25",
      "Income,Expense\n40.50,\n60.00,",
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

describe("suggesting a column each for money out and money in", () => {
  const two = (text: string) => suggest(read(text)).layout;

  it("needs one of each, with an amount in one of them", () => {
    const rows = "\n1.50,\n2.50,0.00\n,9.50";
    expect(two(`Debit,Credit${rows}`)).toBe("two");
    // Without a payment in the period one of them is empty.
    expect(two("Withdrawals,Deposits\n1.50,\n2.50,")).toBe("two");
    for (const names of [
      "Debit,Debit",
      "Debit,Other",
      "Debit/Credit,Credit",
      "Debit Card No.,Credit",
      "Paid,Got",
    ])
      expect(two(names + rows)).toBe("one");
    expect(two("Debit,Credit,Available Credit\n1.50,,9.00\n,2.50,9.00")).toBe(
      "one",
    );
    expect(two("Debit,Credit\n1.50,1.50\n2.50,2.50")).toBe("one");
    expect(two("Debit,Credit\n-1.50,\n-2.50,")).toBe("one");
  });

  it("minds the currency of the account", () => {
    const layout = (text: string, currency: string) =>
      suggest(read(text), currency).layout;
    const dinars = "Debit,Credit\n1.250,\n,2.125";
    expect(layout(dinars, "KWD")).toBe("two");
    expect(layout(dinars, "USD")).toBe("one");
    const dollars = "Debit (USD),Credit (USD)\n1.50,\n,2.50";
    expect(layout(dollars, "USD")).toBe("two");
    expect(layout(dollars, "EUR")).toBe("one");
  });

  it("gives way to a column that is called amount", () => {
    const text = "Amount,Debit,Credit\n-1.50,1.50,\n2.50,,2.50";
    expect(suggest(read(text))).toMatchObject({ amount: "Amount", ...ONE });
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
  const sign = (text: string, kind: AccountKind) => {
    const file = read(text);
    return suggestSign(file, suggest(file).amount, { kind, currency: "USD" });
  };
  const card = { kind: "credit_card", currency: "USD" } as const;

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
    const file = read("Credit,Refunds\n9.00,9.00\n9.00,9.00\n-1.00,-1.00");
    for (const column of ["Credit", "Refunds"])
      expect(suggestSign(file, column, card)).toBeNull();
  });

  it("gives none when most amounts can't be read", () => {
    const file = read("Amount\n75.00-\n250.00\n5.00-");
    expect(suggestSign(file, "Amount", card)).toBeNull();
  });

  it("gives none where either could be right", () => {
    expect(sign(files.DISCOVER, "checking")).toBeNull();
    expect(sign(files.CHASE_CARD, "savings")).toBeNull();
    expect(
      sign("Date,Amount\n2026-03-01,1.00\n2026-03-02,-1.00", "credit_card"),
    ).toBeNull();
  });

  it("says so when no amount is negative", () => {
    // Purchases and payments look alike then, whatever another column says.
    const text = files.SIGN_IN_ANOTHER_COLUMN;
    for (const kind of ["checking", "credit_card"] as const)
      expect(sign(text, kind)).toBe("none negative");
    const file = read(files.CAPITAL_ONE_CARD);
    expect(suggestSign(file, "Debit", card)).toBe("none negative");
  });

  it("counts the amounts that the account's currency allows", () => {
    const file = read("Amount\n10.125\n20.125\n30.00\n-5.00\n-6.00");
    const sign = (currency: string) =>
      suggestSign(file, "Amount", { ...card, currency });
    expect(sign("KWD")).toMatchObject({ positive: "money_out" });
    expect(sign("JPY")).toBeNull();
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
    expect(readAmount(text, "USD")).toBe(amount);
  });

  it.each([
    ["75.00", "", "-75.00"],
    ["", "$1,200.10", "1200.10"],
    ["4.50", "0.00", "-4.50"],
    ["$0", "+500", "500"],
    ["2", "-0", "-2"],
    ["5", "6", null],
    ["", "", null],
    ["0", "0.00", null],
    ["-5", "", null],
    ["", "(5)", null],
    ["5", "abc", null],
  ])("reads %s out and %s in", (moneyOut, moneyIn, amount) => {
    expect(readOneOfTwo(moneyOut, moneyIn, "USD")).toBe(amount);
  });

  it("finds an amount without quotes that a comma cut off", () => {
    expect(isCutOff(["2", "500.00"])).toBe(true);
    expect(isCutOff(["-$2", "500", ""])).toBe(true);
    expect(isCutOff(["2,500.00", "100"])).toBe(false);
    expect(isCutOff(["2.00", "500"])).toBe(false);
    expect(isCutOff(["2", "Oak"])).toBe(false);
  });

  it("turns the amount around and minds the currency", () => {
    expect(readAmount("75.00", "USD", "money_out")).toBe("-75.00");
    expect(readAmount("(75.00)", "USD", "money_out")).toBe("75.00");
    expect(readAmount("$5", "EUR")).toBeNull();
    expect(readAmount("5.5", "JPY")).toBeNull();
  });
});
