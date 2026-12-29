import { expect, it } from "vitest";
import { categories } from "../../(shell)/transactions/filters";
import { breakdown, own, vendors } from "../../preview/cash-flow/fixtures";
import { palette } from "../../palette";
import { addAmounts } from "../charts/charts-format";
import {
  flow,
  opening,
  categoryLine,
  categoryAmount,
  categoryChange,
  ledgerLabel,
  changes,
  comparison,
  periodName,
  suffix,
  whole,
  changeLabel,
  spending,
  vendorRows,
} from "./model";

const latest = (fixture = "normal") =>
  breakdown(fixture, "month").periods.at(-1)!;

it("keeps both sides equal even with three reversals", () => {
  const p = latest("refunds");
  p.sources[0].amount = "1000";
  p.income = "900";
  p.net = "-890";
  const { left, right } = flow(p, categories);
  expect(left.map((l) => l.name)).toEqual([
    "Payroll",
    "Groceries refunds",
    "More than came in",
  ]);
  expect(left[1].category).toBe("groceries");
  expect(right.at(-1)).toMatchObject({
    name: "Bonus taken back",
    amount: "100",
  });
  expect(right.at(-1)?.category).toBeUndefined();
  for (const side of [left, right])
    expect(addAmounts(side.map((l) => l.amount))).toBe("1910");
});

it("keeps seven categories, folds eight and omits zeroes", () => {
  const p = latest();
  expect(flow(p, categories).right).toHaveLength(8);
  p.categories.push({
    category: null,
    amount: "0.00",
    before: "1",
    change: "-1",
  });
  p.net = "0";
  p.income = "2060";
  p.sources = [
    { name: null, amount: "2060" },
    { name: "unused", amount: "0" },
  ];
  expect(flow(p, categories).right).toHaveLength(7);
  expect(flow(p, categories).left.map((l) => l.name)).toEqual([
    "Unknown source",
  ]);
  p.categories.push({
    category: "health",
    amount: "0.19",
    before: "0",
    change: "0.19",
  });
  expect(flow(p, categories).right.at(-1)).toMatchObject({
    name: "2 smaller",
    amount: "10.19",
  });
  p.sources = Array.from({ length: 5 }, (_, i) => ({
    name: String(i),
    amount: "1.01",
  }));
  expect(flow(p, categories).left.at(-1)?.items).toBeUndefined();
  p.sources.push({ name: "extra", amount: "0.23" });
  expect(flow(p, categories).left.at(-1)).toMatchObject({
    name: "2 smaller",
    amount: "1.24",
  });
});

it("uses the owner's category label with a gray fill", () => {
  expect(flow(latest("many"), [...categories, own]).right).toContainEqual(
    expect.objectContaining({
      category: own.id,
      name: own.label,
      fill: palette["on-ink-other"],
    }),
  );
});

it("ranks changes on either side of zero and folds only below ten", () => {
  const p = latest();
  p.categories.push(
    { category: null, amount: "0", before: "11", change: "-11" },
    { category: "health", amount: "9.99", before: "0", change: "9.99" },
    { category: "fees", amount: "0", before: "0", change: "0" },
  );
  const { lines, count } = changes(p, categories);
  expect(count).toBe(3);
  expect(lines.slice(0, 4).map((l) => l.amount)).toEqual([
    "-20",
    "-11",
    "10",
    "9.99",
  ]);
  expect(lines.some((l) => l.name === "Fees")).toBe(false);
});

it("distinguishes an unknown month from zero spending in a category", () => {
  expect(categoryAmount(latest("empty"), "fees")).toBeNull();
  expect(categoryAmount(latest(), "fees")).toBe("0");
  expect(comparison(latest("first"))).toBeNull();
});

it("names periods and inclusive comparison days", () => {
  expect(["2025-12", "2025-Q4", "2025"].map((p) => periodName(p))).toEqual([
    "December 2025",
    "Q4 2025",
    "2025",
  ]);
  for (const [interval, name] of [
    ["month", "November"],
    ["quarter", "Q3"],
    ["year", "2024"],
  ] as const)
    expect(comparison(breakdown("normal", interval).periods.at(-1)!)).toEqual({
      name,
      prefix: "in",
    });
  const p = latest("unfinished");
  expect(comparison(p)).toEqual({ name: "Nov 1 to 12", prefix: "from" });
  expect(suffix(p, "2025-12-12T12:00:00Z")).toBe("so far");
  expect(suffix(p, p.end)).toBe("(partial)");
  p.start = "2026-01-01";
  p.before!.period = "2025-12";
  p.before!.end = p.start;
  expect(comparison(p)?.name).toBe("December 2025");
  p.before!.period = "2025-Q4";
  p.before!.end = "2025-11-13";
  expect(comparison(p)?.name).toBe("Oct 1 to Nov 12, 2025");
});

it("rounds decimal strings and preserves small signed amounts", () => {
  expect(
    ["0", "0.01", "0.5", "-0.49", "4197.95", "9007199254740993.51"].map(whole),
  ).toEqual([
    "$0",
    "$0.01",
    "$1",
    "-$0.49",
    "$4,198",
    "$9,007,199,254,740,994",
  ]);
  expect(changeLabel("0.12")).toBe("+$0.12");
  expect(spending("0.12")).toBe("-$0.12");
  expect(spending("-40")).toBe("$40.00");
});

it("filters Flow before displaying transactions and ranks Compare by change", () => {
  const gas = vendors("normal", "2025-12", "transport").vendors[0];
  const rent = vendors("normal", "2025-12", "housing").vendors[0];
  const old = {
    ...gas,
    name: null,
    amount: "0",
    change: "-60",
    count: 51,
    transactions: gas.transactions.slice(1),
  };
  const all = [gas, rent, old];
  const now = vendorRows(all, "2025-12-01", false);
  expect(now.map((v) => v.name)).toEqual(["Rent", "City Gas"]);
  expect(now[1].transactions).toHaveLength(1);
  expect(now[1].truncated).toBe(false);
  const both = vendorRows(all, "2025-12-01", true);
  expect(both.map((v) => v.name)).toEqual([null, "City Gas", "Rent"]);
  expect(both[0].truncated).toBe(true);
  expect(both[1].transactions).toHaveLength(2);
});

it.each(["0.00", "-10"])(
  "keeps the dollar change alone against %s",
  (before) => {
    const p = latest();
    Object.assign(p.categories[1], {
      before,
      change: before.startsWith("-") ? "80" : "70",
    });
    const label = categoryChange(p, "transport");
    expect(label).toContain(before.startsWith("-") ? "+$80.00" : "+$70.00");
    expect(label).not.toContain("%");
  },
);

it("compares only matched dates, with no percentage on partial coverage or after gaps", () => {
  expect(categoryChange(latest("unfinished"), "transport")).toBe(
    "+$10.00 · $60.00 from Nov 1 to 12",
  );
  expect(
    categoryChange(latest(), "transport", latest("unfinished")),
  ).not.toContain("%");
  expect(categoryChange(latest("first"), "transport")).toBeNull();
  expect(categoryChange(latest("empty"), "groceries")).toBeNull();
  expect(categoryChange(latest(), "groceries")).toBe(
    "-$20.00 · 7.4% below November",
  );
});

it("counts only current purchases, names refunds and avoids a truncated count", () => {
  const start = "2025-12-01";
  const [gas] = vendors("normal", "2025-12", "transport").vendors;
  const [refund] = vendors("refunds", "2025-12", "groceries").vendors;
  expect(ledgerLabel(Array(8).fill(gas), start)).toBe("View 8 purchases");
  expect(ledgerLabel([gas, refund], start)).toBe("View 2 transactions");
  expect(ledgerLabel([{ ...gas, count: 51 }], start)).toBe("View transactions");
});

it("reopens the original row and selected date against refreshed categories", () => {
  const { periods } = breakdown("normal", "month");
  const target = {
    category: "transport",
    period: "2025-12",
    selected: "2025-11",
    compare: false,
  };
  expect(opening(periods, target, categories)).toMatchObject({
    index: 5,
    cursor: 4,
    panel: { name: "Transport" },
  });
  periods[5].categories = periods[5].categories.filter(
    (row) => row.category !== "transport",
  );
  expect(opening(periods, target, categories).panel).toBeUndefined();
});

it.each(["health", "shopping"] as const)(
  "keeps the shared %s color on ink",
  (id) => {
    expect(categoryLine(id, "12.80", categories)).toMatchObject({
      key: id,
      fill: palette[`on-ink-${id}`],
    });
  },
);
