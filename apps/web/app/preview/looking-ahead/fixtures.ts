import type {
  Forecast,
  Payment,
  Recurring,
} from "../../components/overview/payments";
import { addAmounts } from "../../components/charts/charts-format";

const as_of = "2025-12-22T12:00:00Z";
function item(
  id: string,
  name: string,
  category: string,
  amount: string,
  rhythm: Payment["rhythm"] = "monthly",
): Payment {
  const [months, days] = {
    weekly: [0, 7],
    every_two_weeks: [0, 14],
    monthly: [1, 0],
    quarterly: [3, 0],
    twice_a_year: [6, 0],
    yearly: [12, 0],
  }[rhythm];
  const date = (i: number) =>
    new Date(Date.UTC(2025, 11 - i * months, 10 - i * days))
      .toISOString()
      .slice(0, 10);
  const costs = Array.from({ length: 12 }, (_, i) =>
    id === "stream" && i > 0
      ? "14.99"
      : id === "power" && i > 0
        ? ["76.02", "90.12", "84.31"][i % 3]
        : amount,
  );
  const count = months ? 12 / months : days === 7 ? 52 : 26;
  const a_year = addAmounts(Array(count).fill(amount));
  return {
    id,
    name,
    category,
    amount,
    amount_before: id === "stream" ? "14.99" : null,
    rhythm,
    varies: id === "power",
    expected: amount,
    last_on: date(0),
    next_on: date(-1),
    stopped: false,
    dropped: false,
    a_month: {
      quarterly: "20.00",
      yearly: "10.00",
      twice_a_year: "15.00",
      weekly: "26.00",
      every_two_weeks: "21.67",
      monthly: amount,
    }[rhythm],
    a_year,
    transactions: costs.map((cost, i) => ({
      id: id + i,
      account_id: "synthetic",
      merchant: name,
      currency: "USD",
      amount: "-" + cost,
      posted_on: date(i),
    })),
    schedule: null,
  };
}
export function recurring(name = "normal"): Recurring {
  const payments = [
    item("rent", "Rent", "housing", "1450.00"),
    item("power", "Power company", "utilities", "87.13"),
    item("phone", "Phone", "utilities", "65.00"),
    item("stream", "Netflix", "entertainment", "17.99"),
  ];
  if (name === "long")
    payments[0].name = "Very long synthetic merchant " + "A".repeat(80);
  if (name === "rhythms")
    payments.push(
      item("paper", "Paper", "other", "6.00", "weekly"),
      item("flowers", "Flowers", "shopping", "10.00", "every_two_weeks"),
      item("water", "Water", "utilities", "60.00", "quarterly"),
      item("club", "Club", "health", "90.00", "twice_a_year"),
      item("books", "Books", "shopping", "120.00", "yearly"),
    );
  if (name === "stopped")
    Object.assign(payments[0], {
      stopped: true,
      next_on: null,
      last_on: "2025-10-12",
    });
  if (name === "dropped") payments.slice(1).forEach((p) => (p.dropped = true));
  if (name === "empty" || name === "none" || name === "new")
    payments.length = 0;
  const active = payments.filter((p) => !p.stopped && !p.dropped);
  return {
    as_of,
    currency: "USD",
    payments,
    a_month: addAmounts(active.map((p) => p.a_month)),
    a_year: addAmounts(active.map((p) => p.a_year)),
    upcoming_until: "2026-02-01",
    upcoming: active.map((p) => ({
      id: p.id,
      due_on: p.next_on!,
      amount: p.expected,
    })),
  };
}
// Newest first. The middle two come to 943.00.
const history = [
  ["2025-11", "1010.00", false],
  ["2025-10", "943.00", true],
  ["2025-09", "890.00", false],
  ["2025-08", "943.00", true],
  ["2025-07", "975.00", false],
  ["2025-06", "900.00", false],
] as const;
/** One large purchase and one of $100.00 make up each month. */
export function purchases(month: string) {
  const [, amount] = history.find(([m]) => m === month)!;
  const rows = [
    ["Grocer", "groceries", addAmounts([amount, "-100.00"])],
    ["Bookshop", "shopping", "100.00"],
  ];
  return {
    month,
    amount,
    transactions: rows.map(([merchant, , cost], i) => ({
      id: month + i,
      account_id: "synthetic",
      merchant,
      currency: "USD",
      amount: "-" + cost,
      posted_on: month + "-1" + i,
    })),
  };
}
export function forecast(name = "ready"): Forecast {
  const list = recurring(name);
  const fresh = name === "new";
  const saved = {
    month: "2025-11",
    income: "1000",
    spending: "583.47",
    saved: "416.53",
    percent: "41.65",
    partial: name === "partial",
    in_cash: "116.53",
    moved: "300.00",
  };
  if (name === "moved")
    Object.assign(saved, { in_cash: "-283.47", moved: "700.00" });
  if (name === "back")
    Object.assign(saved, { in_cash: "500.00", moved: "-83.47" });
  return {
    recurring: list,
    ahead: {
      as_of,
      currency: "USD",
      next_month: "2026-01",
      expected: fresh
        ? null
        : {
            total: addAmounts([list.a_month, "943.00"]),
            recurring: list.a_month,
            other: "943.00",
            due: list.upcoming.map((u) => {
              const payment = list.payments.find((p) => p.id === u.id)!;
              const { name, category, varies } = payment;
              return { ...u, name, category, varies };
            }),
            months: history.map(([month, amount, middle]) => ({
              month,
              amount,
              middle,
              transactions: 2,
              categories: [
                {
                  category: "groceries",
                  amount: addAmounts([amount, "-100.00"]),
                },
                { category: "shopping", amount: "100.00" },
              ],
            })),
          },
      needed_months: 3,
      full_months: fresh ? 1 : 6,
      ready_in: fresh ? "2026-02" : null,
      saved:
        name === "overspent"
          ? {
              ...saved,
              spending: "1023.17",
              saved: null,
              overspent: "23.17",
              in_cash: null,
              moved: null,
              percent: null,
            }
          : { ...saved, overspent: null },
    },
  };
}
