import type { components } from "@finance/api-client";
import { categoryColor } from "../category";
import { palette } from "../../palette";
import {
  addAmounts,
  percentOf,
  rankByAmount,
  toPlotNumber,
} from "../charts/charts-format";
import { money, signed } from "../overview/format";
import {
  amountDirection,
  categoryLabel,
} from "../transactions/transactions.format";
import type { TransactionCategoryOption } from "../transactions/transactions.types";

type Schema = components["schemas"];
export type Period = Schema["BreakdownPeriod"];
export type Vendor = Schema["SpentVendor"];
export type Categories = readonly TransactionCategoryOption[];
export type Line = {
  key: string;
  name: string;
  amount: string;
  fill: string;
  category?: string;
  items?: Line[];
};

export const magnitude = (amount: string) => amount.replace(/^-/, "");
export const size = (amount: string) => Math.abs(toPlotNumber(amount) ?? 0);
export const nonzero = (amount: string) => amountDirection(amount) !== "none";
const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
export function wholeDollars(amount: string) {
  return dollars.format(amount as Intl.StringNumericLiteral);
}
export function whole(amount: string) {
  const label = wholeDollars(amount);
  return nonzero(amount) && !/[1-9]/.test(label) ? money(amount) : label;
}
export const changeLabel = (amount: string) => signed(amount, whole(amount));
export function spending(amount: string) {
  return money(amount.startsWith("-") ? magnitude(amount) : "-" + amount);
}

function dateLabel(day: string, month: "short" | "long", includeDay = false) {
  return new Date(day).toLocaleDateString("en-US", {
    timeZone: "UTC",
    month,
    day: includeDay ? "numeric" : undefined,
  });
}
export const dayLabel = (day: string) => dateLabel(day, "short", true);
export function periodName(period: string, brief = false) {
  const [year, part] = period.split("-");
  if (!part) return year;
  const name = part.startsWith("Q") ? part : dateLabel(period + "-01", "long");
  return brief ? name : name + " " + year;
}
export function suffix(p: Period, asOf: string) {
  return p.end > asOf.slice(0, 10) ? "so far" : p.partial ? "(partial)" : "";
}
export function comparison({
  before,
  start,
}: {
  before?: { period: string; end: string } | null;
  start: string;
}) {
  if (!before) return null;
  const sameYear = before.period.slice(0, 4) === start.slice(0, 4);
  if (before.end >= start)
    return { prefix: "in", name: periodName(before.period, sameYear) };
  const [year, part] = before.period.split("-");
  const month = part?.startsWith("Q")
    ? String(1 + 3 * (Number(part[1]) - 1)).padStart(2, "0")
    : (part ?? "01");
  const first = year + "-" + month + "-01";
  const end = new Date(before.end);
  end.setUTCDate(end.getUTCDate() - 1);
  const last = end.toISOString().slice(0, 10);
  const to =
    last.slice(0, 7) === first.slice(0, 7) ? end.getUTCDate() : dayLabel(last);
  const days = dayLabel(first) + (last === first ? "" : " to " + to);
  return {
    prefix: last === first ? "on" : "from",
    name: days + (sameYear ? "" : ", " + year),
  };
}

export function categoryLine(
  id: string | null,
  amount: string,
  categories: Categories,
): Line {
  const key = id ?? "uncategorized";
  return {
    key,
    category: key,
    amount,
    name: categoryLabel(id, categories),
    fill: palette[`on-ink-${categoryColor(id)}`],
  };
}
function categoryRow(p: Period, key: string) {
  return p.categories.find((c) => (c.category ?? "uncategorized") === key);
}

export function categoryChange(p: Period, key: string, previous?: Period) {
  const prior = comparison(p);
  const row = categoryRow(p, key);
  if (
    p.spending === null ||
    !prior ||
    row?.before == null ||
    row.change === null
  )
    return null;
  const { change, before } = row;
  const direction = amountDirection(change);
  const difference = signed(change, money(change));
  // A partial period can have a matched date range, never compare it to a full month.
  const percent =
    !p.partial &&
    !previous?.partial &&
    p.before?.end === p.start &&
    direction !== "none"
      ? percentOf(magnitude(change), before)?.replace(".0%", "%")
      : null;
  if (!percent)
    return (
      difference + " · " + money(before) + " " + prior.prefix + " " + prior.name
    );
  return (
    difference +
    " · " +
    percent +
    (direction === "in" ? " above " : " below ") +
    prior.name
  );
}

export function ledgerLabel(vendors: Vendor[] | undefined, start: string) {
  if (!vendors || vendors.some((v) => v.count > v.transactions.length))
    return "View transactions";
  const rows = vendors.flatMap((v) =>
    v.transactions.filter((t) => t.posted_on >= start),
  );
  if (!rows.length) return "View transactions";
  const noun = rows.every((t) => amountDirection(t.amount) === "out")
    ? "purchase"
    : "transaction";
  return "View " + rows.length + " " + noun + (rows.length === 1 ? "" : "s");
}

export function categoryAmount(p: Period, key: string) {
  return p.spending === null ? null : (categoryRow(p, key)?.amount ?? "0");
}

function fold(rows: Line[], limit: number, key: string, fill: string) {
  const sorted = rankByAmount(rows);
  if (sorted.length <= limit) return sorted;
  const items = sorted.splice(limit - 1);
  return [
    ...sorted,
    {
      key,
      items,
      name: items.length + " smaller",
      fill,
      amount: addAmounts(items.map((i) => i.amount)),
    },
  ];
}

export function flow(p: Period, categories: Categories) {
  const mint = palette.mint;
  const gray = palette["on-ink-other"];
  const paid: Line[] = [],
    taken: Line[] = [],
    spent: Line[] = [],
    refunds: Line[] = [];
  p.sources.forEach(({ name, amount }, i) => {
    if (!nonzero(amount)) return;
    const negative = amount.startsWith("-");
    const source = {
      key: "source" + i,
      name: (name || "Unknown source") + (negative ? " taken back" : ""),
      amount: magnitude(amount),
      fill: mint,
    };
    if (negative) taken.push(source);
    else paid.push(source);
  });
  for (const { category, amount } of p.categories) {
    if (!nonzero(amount)) continue;
    const row = categoryLine(category, magnitude(amount), categories);
    if (amount.startsWith("-"))
      refunds.push({ ...row, name: row.name + " refunds" });
    else spent.push(row);
  }
  const left = [
    ...fold(paid, 5, "income-group", mint),
    ...fold(refunds, 7, "refund-group", gray),
  ];
  const right = [
    ...fold(spent, 7, "spending-group", gray),
    ...fold(taken, 5, "taken-group", mint),
  ];
  if (p.net && nonzero(p.net)) {
    const negative = p.net.startsWith("-");
    const side = negative ? left : right;
    side.push({
      key: "net",
      name: negative ? "More than came in" : "Kept",
      amount: magnitude(p.net),
      fill: negative ? palette.white : mint,
    });
  }
  return { left, right };
}

function byChange<T extends { change: string | null }>(items: T[]) {
  return rankByAmount(
    items.flatMap((item) =>
      item.change === null
        ? []
        : [{ item, amount: magnitude(item.change), change: item.change }],
    ),
  );
}
export function changes(p: Period, categories: Categories) {
  const rows = byChange(
    p.categories.filter(
      (c) => nonzero(c.amount) || (c.before && nonzero(c.before)),
    ),
  );
  const lines = rows.map(({ item, change }) =>
    categoryLine(item.category, change, categories),
  );
  const count = rows.filter(
    ({ amount }) => BigInt(amount.split(".")[0]) >= 10n,
  ).length;
  return { lines, count };
}
export function vendorRows(vendors: Vendor[], start: string, compare: boolean) {
  const rows = vendors.map((v) => ({
    ...v,
    truncated: v.count > v.transactions.length,
  }));
  if (compare) return byChange(rows).map(({ item }) => item);
  return rankByAmount(
    rows
      .map((v) => ({
        ...v,
        transactions: v.transactions.filter((t) => t.posted_on >= start),
      }))
      .filter((v) => v.transactions.length),
  );
}

export const trendStart = (end: number) => Math.max(0, end - 5);
export type Target = {
  period: string;
  compare: boolean;
  category?: string;
  selected?: string;
};
export function opening(
  periods: Period[],
  target: Target,
  categories: Categories,
) {
  const index = periods.findIndex((p) => p.period === target.period);
  const p = periods[index];
  if (!p) return { index: periods.length - 1, compare: false };
  const key = target.category;
  const row = key ? categoryRow(p, key) : undefined;
  // A row can still be opened at zero from Spending or Compare.
  const cursor = target.selected
    ? periods.findIndex((period) => period.period === target.selected)
    : -1;
  return {
    index,
    compare: target.compare && !!p.before,
    cursor: cursor >= trendStart(index) && cursor <= index ? cursor : undefined,
    panel:
      row && (target.selected || nonzero(row.amount))
        ? categoryLine(row.category, row.amount, categories)
        : undefined,
  };
}
