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
import { addMonths } from "../overview/period";
import {
  amountDirection,
  categoryLabel,
} from "../transactions/transactions.format";
import type { TransactionCategoryOption } from "../transactions/transactions.types";

type Schema = components["schemas"];
export type Interval = Schema["Interval"];
export type Recaps = Schema["Recaps"];
export type Recap = Recaps["months"][number];
type Before = NonNullable<Schema["BreakdownPeriod"]["before"]>;
type Newer = "income" | "income_change" | "net_change";
/** An API that is older than the website leaves the newest fields out. */
export type Period = Omit<Schema["BreakdownPeriod"], "late" | "before"> & {
  late?: Schema["BreakdownPeriod"]["late"];
  before: (Omit<Before, Newer> & Partial<Pick<Before, Newer>>) | null;
};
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
export function intervalOf(period: string): Interval {
  const [, part] = period.split("-");
  return !part ? "year" : part.startsWith("Q") ? "quarter" : "month";
}
/** Whether it still goes on, so that its figures are those so far. */
export const goesOn = (p: Pick<Period, "end">, asOf: string) =>
  p.end > asOf.slice(0, 10);
const days = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});
/** The first and the last day that it has by now. */
export function dates(p: Pick<Period, "start" | "end">, asOf: string) {
  const last = new Date(p.end);
  last.setUTCDate(last.getUTCDate() - 1);
  const today = new Date(asOf.slice(0, 10));
  const start = new Date(p.start);
  const until = today < last && today >= start ? today : last;
  return days.formatRange(start, until).replace(/\s–\s/, "–");
}
export function suffix(p: Period, asOf: string) {
  return p.end > asOf.slice(0, 10) ? "so far" : p.partial ? "(partial)" : "";
}
function firstDay(period: string) {
  const [year, part] = period.split("-");
  const month = part?.startsWith("Q")
    ? String(1 + 3 * (Number(part[1]) - 1)).padStart(2, "0")
    : (part ?? "01");
  return year + "-" + month + "-01";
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
  const first = firstDay(before.period);
  const end = new Date(before.end);
  end.setUTCDate(end.getUTCDate() - 1);
  const last = end.toISOString().slice(0, 10);
  const to =
    last.slice(0, 7) === first.slice(0, 7) ? end.getUTCDate() : dayLabel(last);
  const days = dayLabel(first) + (last === first ? "" : " to " + to);
  return {
    prefix: last === first ? "on" : "from",
    name: days + (sameYear ? "" : ", " + first.slice(0, 4)),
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

/**
 * What can be said about a period. A finished month follows its review (ADR 0052), and so
 * does a longer period with its finished months. For any other, an account that begins
 * within it leaves open what was kept.
 */
export function standing(p: Period, recaps?: Recaps | null) {
  const months = recaps?.months ?? [];
  const between = (start: string, end: string) =>
    months.filter(({ month }) => month + "-01" >= start && month + "-01" < end);
  /** Finished months without any transaction. Only those have no recap. */
  const without = (start: string, end: string) => {
    const found: string[] = [];
    const oldest = months.at(-1)?.month;
    const now = recaps?.as_of.slice(0, 7) ?? "";
    let month = start.slice(0, 7);
    while (oldest && month + "-01" < end && month < now) {
      if (month > oldest && !months.some((each) => each.month === month))
        found.push(month);
      month = addMonths(month, 1);
    }
    return found;
  };
  const incomplete = (month: Recap) =>
    month.missing.length > 0 || month.unsaved || month.other_currencies;
  const at = months.findIndex(({ month }) => month === p.period);
  const recap = at < 0 ? undefined : months[at];
  const within = between(p.start, p.end);
  const earlier = p.before
    ? between(firstDay(p.before.period), p.start)
    : undefined;
  /** The accounts that a finished month has a gap from. */
  const missing = [...new Set(within.flatMap((month) => month.missing))];
  const empty = p.net === null ? [] : without(p.start, p.end);
  const known =
    p.net !== null &&
    !missing.length &&
    !empty.length &&
    (!!recap || !p.late?.length);
  // The oldest one was never compared there, so it says nothing about this.
  const apart = !!recap && !recap.change && at < months.length - 1;
  return {
    recap,
    before: at < 0 ? undefined : months[at + 1],
    missing,
    empty,
    known,
    comparable:
      known &&
      !!earlier &&
      !apart &&
      ![...within, ...earlier].some(incomplete) &&
      !without(firstDay(p.before!.period), p.start).length,
  };
}

/** Income and what was left over beside the period before. Null where not known. */
export function incomeBefore(p: Period, previous?: Period, recap?: Recap) {
  if (!p.before) return null;
  const { income, income_change: change, net_change: net } = p.before;
  if (income != null && change != null && net != null)
    return { income, change, net };
  // An older API has it only for a finished month.
  if (income === undefined && recap?.change && previous?.income != null)
    return {
      income: previous.income,
      change: recap.change.income,
      net: recap.change.kept,
    };
  return null;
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

const sum = (amounts: string[]) => (amounts.length ? addAmounts(amounts) : "0");

/** The totals of `flow`, for one ribbon each. Null where there is nothing to draw. */
export function totals(p: Period) {
  const part = (amounts: string[], out: boolean) =>
    magnitude(
      sum(
        amounts.filter(
          (amount) => amountDirection(amount) === (out ? "out" : "in"),
        ),
      ),
    );
  const sources = p.sources.map((source) => source.amount);
  const categories = p.categories.map((category) => category.amount);
  const paid = part(sources, false);
  const spent = part(categories, false);
  if (p.net === null || !nonzero(paid) || !nonzero(spent)) return null;
  const refunded = part(categories, true);
  const taken = part(sources, true);
  const short = p.net.startsWith("-");
  const gray = palette["on-ink-other"];
  const line = (key: string, name: string, amount: string, fill: string) => ({
    key,
    name,
    amount,
    fill,
  });
  const some = (lines: Line[]) => lines.filter(({ amount }) => nonzero(amount));
  return {
    /** Whether the ribbons have the same income and spending as the totals. */
    exact: !nonzero(refunded) && !nonzero(taken),
    left: some([
      line("refunds", "Refunds", refunded, gray),
      line("income", "Income", paid, palette.mint),
      line("shortfall", "Shortfall", short ? magnitude(p.net) : "0", gray),
    ]),
    right: some([
      line(
        "spending",
        nonzero(refunded) ? "Spent before refunds" : "Spending",
        spent,
        palette["on-ink-spending"],
      ),
      line("taken", "Income taken back", taken, gray),
      line("kept", "Kept", short ? "0" : p.net, palette.mint),
    ]),
  };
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
