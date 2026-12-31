import type { components } from "@finance/api-client";
import type { Vendor } from "../../components/cash-flow-view/model";
type Schema = components["schemas"];
type Period = Schema["BreakdownPeriod"];
export const own = {
  id: "a0000000-0000-4000-8000-000000000001",
  own: "spending",
  spending: true,
  label: "Weekend trips with friends and family",
} as const;
const as_of = "2026-01-01T12:00:00Z";

function period(
  label: string,
  start: string,
  end: string,
  previous: string | undefined,
  fixture: string,
): Period {
  const empty = fixture === "empty";
  const more = fixture === "overspent";
  const many = fixture === "many";
  const refunds = fixture === "refunds";
  const older = fixture === "older";
  const before =
    previous && !empty && fixture !== "first"
      ? {
          period: previous,
          end:
            fixture === "unfinished" && label === "2025-12"
              ? "2025-11-13"
              : start,
          income: "2600",
          income_change: refunds ? "-100" : "0",
          net_change: older
            ? "0"
            : more
              ? "-4110"
              : many
                ? "-160"
                : refunds
                  ? "180"
                  : "10",
          spending: "2070",
          change: older
            ? "0"
            : more
              ? "4110"
              : many
                ? "160"
                : refunds
                  ? "-280"
                  : "-10",
        }
      : null;
  function row(category: string, amount: string, was = amount, change = "0") {
    return {
      category,
      amount,
      before: before ? was : null,
      change: before ? change : null,
    };
  }
  return {
    period: label,
    start,
    end,
    partial: fixture === "unfinished",
    late: [],
    before,
    income: empty ? null : refunds ? "2500" : "2600",
    spending: empty
      ? null
      : older
        ? "2070"
        : more
          ? "6180"
          : many
            ? "2230"
            : refunds
              ? "1790"
              : "2060",
    net: empty
      ? null
      : older
        ? "530"
        : more
          ? "-3580"
          : many
            ? "370"
            : refunds
              ? "710"
              : "540",
    sources: empty
      ? []
      : [
          { name: "Payroll", amount: "2600" },
          ...(refunds ? [{ name: "Bonus", amount: "-100" }] : []),
        ],
    categories: empty
      ? []
      : [
          row("housing", "1450"),
          row(
            "transport",
            older ? "60" : more ? "4190" : "70",
            "60",
            older ? "0" : more ? "4130" : "10",
          ),
          row(
            "groceries",
            older ? "270" : refunds ? "-20" : "250",
            "270",
            older ? "0" : refunds ? "-290" : "-20",
          ),
          row("dining", "130"),
          row("utilities", "125"),
          row("shopping", "25"),
          row("entertainment", "10"),
          ...(many
            ? [
                row(own.id, "100", "0", "100"),
                row("health", "50", "0", "50"),
                row("fees", "20", "0", "20"),
              ]
            : []),
        ],
  };
}

export function breakdown(
  fixture: string,
  interval: Schema["Interval"],
): Schema["Breakdown"] {
  const labels =
    interval === "month"
      ? ["2025-07", "2025-08", "2025-09", "2025-10", "2025-11", "2025-12"]
      : interval === "quarter"
        ? ["2025-Q3", "2025-Q4"]
        : ["2024", "2025"];
  const starts =
    interval === "month"
      ? labels.map((l) => l + "-01")
      : interval === "quarter"
        ? ["2025-07-01", "2025-10-01"]
        : ["2024-01-01", "2025-01-01"];
  return {
    interval,
    currency: "USD",
    as_of: fixture === "unfinished" ? "2025-12-12T12:00:00Z" : as_of,
    periods: labels.map((label, i) =>
      period(
        label,
        starts[i],
        starts[i + 1] ?? "2026-01-01",
        interval === "month" && i === 2 ? undefined : labels[i - 1],
        i === labels.length - 1
          ? fixture
          : i === 1 && interval === "month"
            ? "empty"
            : "older",
      ),
    ),
  };
}

export function vendors(
  fixture: string,
  label: string,
  key: string,
): Schema["Vendors"] {
  const report = breakdown(
    fixture,
    label.includes("Q") ? "quarter" : label.includes("-") ? "month" : "year",
  );
  const p = report.periods.find((p) => p.period === label)!;
  const c = p.categories.find((c) => c.category === key);
  if (!c)
    return {
      as_of,
      currency: "USD",
      period: label,
      start: p.start,
      vendors: [],
    };
  const name =
    key === "transport" ? "City Gas" : key === "housing" ? "Rent" : null;
  function transaction(amount: string, posted_on: string) {
    return {
      id: posted_on,
      account_id: "example",
      merchant: name,
      amount: amount.startsWith("-") ? amount.slice(1) : "-" + amount,
      posted_on,
      currency: "USD",
    };
  }
  const transactions = [transaction(c.amount, p.start)];
  if (c.before && c.before !== "0")
    transactions.push(
      transaction(
        c.before,
        report.periods[report.periods.indexOf(p) - 1].start,
      ),
    );
  const vendor: Vendor = {
    ...c,
    name,
    key: name?.toLowerCase() ?? null,
    transactions,
    count: transactions.length,
  };
  return {
    as_of,
    currency: "USD",
    period: label,
    start: p.start,
    vendors: [vendor],
  };
}
