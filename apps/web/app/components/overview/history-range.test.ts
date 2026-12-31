import { expect, it, vi } from "vitest";
import {
  comparable,
  fitHistory,
  periodsFor,
  shapeOf,
  trackedSince,
  withoutTheEmptyStart,
  type FittedOverview,
} from "./history-range";

type Point = FittedOverview["history"][number];
const same = { amount: "0", percent: "0.00" };
const none = { amount: null, percent: null };

/** One point for each amount, the last in the given month. Null is unknown. */
function months(last: string, amounts: (number | null)[]): Point[] {
  return amounts.map((amount, index) => {
    const day = new Date(last + "-01");
    day.setUTCMonth(day.getUTCMonth() - (amounts.length - 1 - index));
    return {
      period: day.toISOString().slice(0, 7),
      day: day.toISOString().slice(0, 10),
      amount: amount === null ? null : String(amount),
      partial: false,
      change: same,
      change_to_end: amount === null ? none : same,
    };
  });
}

const report = (history: Point[]): FittedOverview => ({
  as_of: history.at(-1)!.day + "T12:00:00Z",
  currency: "USD",
  coverage: { included: 1, total: 1, unavailable: [], unsupported: [] },
  warnings: [],
  day: history.at(-1)!.day,
  oldest_balance: history.at(-1)!.day,
  net_worth: history.at(-1)!.amount,
  assets: null,
  debts: null,
  change: { since: "2025-01-31", baseline: null, ...none },
  interval: "month",
  estimated_history: null,
  history,
});
const names = (history: Point[], month?: string) =>
  periodsFor(report(history), month).map(({ name }) => name);
const count = (length: number) => Array.from({ length }, (_, n) => n + 1);

it("leaves out the empty months before the first balance, but keeps a gap", () => {
  const history = months("2026-08", [null, null, 5, null, 7]);
  expect(withoutTheEmptyStart(history).map(({ amount }) => amount)).toEqual([
    "5",
    null,
    "7",
  ]);
  expect(withoutTheEmptyStart(months("2026-08", [null, null]))).toEqual([]);
});

it("compares only days with the same accounts, and none without a last balance", () => {
  const history = months("2026-08", [1, 2, 9, 9]).map((point, index) =>
    index < 2 ? { ...point, change_to_end: none } : point,
  );
  expect(comparable(history)).toEqual(history.slice(2));
  expect(comparable(months("2026-08", [1, null]))).toEqual([]);
});

it("tracks from the first day on which nothing was missing", () => {
  const history = months("2026-08", [1, null, 3, 4]);
  expect(trackedSince(history)).toBe(history[2]);
  const partial = history.map((point) => ({ ...point, partial: true }));
  expect(trackedSince(partial)).toBe(partial[0]);
  expect(trackedSince(months("2026-08", [1, null]))).toBeUndefined();
});

it("draws nothing for a few points, little for a flat line, and the rest in full", () => {
  expect(shapeOf(months("2026-08", [null, 1, 2]), "month", false)).toBe("none");
  expect(shapeOf(months("2026-08", [2, 2, 2]), "month", false)).toBe("short");
  expect(shapeOf(months("2026-08", [1, 2, 3]), "month", false)).toBe("full");
  expect(shapeOf(months("2026-08", count(13)), "day", true)).toBe("none");
  expect(shapeOf(months("2026-08", count(14)), "day", true)).toBe("short");
});

it("asks for the days of a young history alone", async () => {
  const young = report(months("2026-08", [null, null, 5]));
  const days = { ...young, interval: "day" as const };
  const load = vi.fn().mockResolvedValue(days);
  expect(await fitHistory(Promise.resolve(young), load)).toEqual({
    ...young,
    recent: days,
  });
  expect(load).toHaveBeenCalledWith({ start: "2026-08-01", interval: "day" });
  // A balance that arrived between the two reads, and a failure.
  load.mockResolvedValueOnce({ ...days, net_worth: "6" });
  expect(await fitHistory(Promise.resolve(young), load)).toBe(young);
  load.mockRejectedValueOnce(new Error());
  expect(await fitHistory(Promise.resolve(young), load)).toBe(young);
  load.mockClear();
  const grown = report(months("2026-08", [1, 2, 3]));
  expect(await fitHistory(Promise.resolve(grown), load)).toBe(grown);
  expect(load).not.toHaveBeenCalled();
});

it("offers only periods that have something of their own to show", () => {
  expect(names(months("2026-08", count(12)))).toEqual([
    "1M",
    "3M",
    "YTD",
    "1Y",
  ]);
  // In March the year to date is the latest three months, in January the latest one.
  expect(names(months("2026-03", count(12)))).toEqual(["1M", "3M", "1Y"]);
  expect(names(months("2026-01", count(12)))).toEqual(["1M", "3M", "1Y"]);
  expect(names(months("2026-02", count(12)))).toEqual(["1M", "3M", "1Y"]);
  // Cash flow still ends in December, so the year to date is the whole year.
  const both = months("2026-01", count(13));
  expect(names(both, "2025-12")).toEqual(["1M", "3M", "1Y"]);
  expect(names(months("2026-08", [null, null, 1, 2, 3]))).toEqual(["1M", "1Y"]);
  expect(names(months("2026-08", [null, 1, 2]))).toEqual([]);
  expect(periodsFor(null)).toEqual([]);
});
