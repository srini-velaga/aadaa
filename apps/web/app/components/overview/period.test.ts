import { expect, it, vi } from "vitest";
import {
  coveredPeriod,
  drawsDays,
  firstMonth,
  linkTo,
  PERIODS,
  unfinishedMonth,
} from "./period";

const month = { income: null, spending: null, net: null, partial: true };
const months = [
  { ...month, period: "2025-11" },
  { ...month, period: "2025-12" },
];

it.each([
  ["2025-12", ["2025-12", "2025-10", "2025-01", "2025-01"]],
  ["2026-01", ["2026-01", "2025-11", "2026-01", "2025-02"]],
  ["2024-02", ["2024-02", "2023-12", "2024-01", "2023-03"]],
])("counts every period back from %s", (last, starts) => {
  expect(PERIODS.map((period) => firstMonth(period, last))).toEqual(starts);
});

it("draws days only for one month, and only as many as the API sends", () => {
  const [month, quarter] = PERIODS;
  expect(drawsDays(month, "2025-12", "2025-12-09")).toBe(true);
  expect(drawsDays(month, "2025-12", "2026-01-01")).toBe(true);
  expect(drawsDays(month, "2025-12", "2027-12-01")).toBe(false);
  expect(drawsDays(month, "2025-12", undefined)).toBe(false);
  expect(drawsDays(quarter, "2025-10", "2025-12-09")).toBe(false);
});

it.each([
  ["2025-12-09T23:59:00Z", "Dec 9, 2025. December is not over.", "2025-12"],
  ["2025-12-31T23:59:00Z", "Dec 31, 2025. December is not over.", "2025-12"],
  ["2026-01-01T00:00:00Z", "Dec 31, 2025", null],
])("read at %s, covers the days until then", (as_of, end, unfinished) => {
  expect(coveredPeriod({ months, as_of })).toBe(`Nov 1, 2025 to ${end}`);
  expect(unfinishedMonth({ months, as_of })).toBe(unfinished);
});

it("puts filters in an address only where nobody signs in", () => {
  expect(linkTo(months, undefined, "dining")).toEqual({
    href: "/transactions?start=2025-11-01&end=2026-01-01&category=dining",
  });
  const open = vi.fn();
  const link = linkTo(months, open, "dining");
  expect(link.href).toBe("/transactions");
  expect(open).not.toHaveBeenCalled();
  link.onNavigate!();
  expect(open).toHaveBeenCalledWith(
    expect.objectContaining({
      dateFrom: "2025-11-01",
      dateTo: "2025-12-31",
      categoryId: "dining",
    }),
  );
});
