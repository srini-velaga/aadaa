import { expect, it, vi } from "vitest";
import { AS_OF, breakdown } from "../../preview/pace/cash";
import { recaps } from "../../preview/pace/recaps";
import { keptIsKnown, type Checks } from "./kept";
import { activityScope } from "./month-so-far";

const names = [
  { id: "one", name: "Everyday checking" },
  { id: "two", name: "Rewards card" },
];
const of = (included: number, unavailable: string[]) => ({
  coverage: {
    included,
    total: included + unavailable.length,
    unavailable,
    unsupported: [],
  },
});

it("names the accounts behind the activity only where some are missing", () => {
  expect(activityScope(of(2, []), names)).toBeNull();
  expect(activityScope(of(1, ["two"]), names)).toBe("Everyday checking only");
  expect(activityScope(of(1, ["two"]), null)).toBe("From 1 of 2 accounts");
  // What is on screen cannot be missing.
  expect(activityScope(of(1, ["two"]), names, ["two"])).toBeNull();
  // An archived account without activity is not missed.
  expect(activityScope(of(2, ["archived"]), names)).toBeNull();
  expect(activityScope(of(1, ["two", "archived"]), names)).toBe(
    "Everyday checking only",
  );
});

it.each([
  ["a finished month", "normal", "2026-11", true],
  [
    "a finished month with a gap, such as a file that ends early",
    "missing",
    "2026-11",
    false,
  ],
  ["a finished month whose recap fails", "failed", "2026-11", false],
  ["the month so far", "normal", "2026-12", true],
])(
  "says what was kept only where Trends does: %s",
  async (_, name, period, known) => {
    const loadRecaps = vi.fn(async () =>
      name === "failed" ? null : recaps(name),
    );
    const answer = breakdown(name === "failed" ? "normal" : name, "month");
    const months = answer.periods
      .filter((each) => each.period <= period)
      .map((each) => ({ ...each, late: undefined }));
    const report = { as_of: AS_OF, months } as unknown as Parameters<
      typeof keptIsKnown
    >[0];
    const loadBreakdown = async () =>
      answer as Awaited<ReturnType<Checks["loadBreakdown"]>>;
    expect(await keptIsKnown(report, { loadBreakdown, loadRecaps })).toBe(
      known,
    );
    // Only a finished month has a recap.
    expect(loadRecaps).toHaveBeenCalledTimes(period === "2026-12" ? 0 : 1);
    expect(
      await keptIsKnown(report, {
        loadBreakdown: async () => null,
        loadRecaps,
      }),
    ).toBe(false);
  },
);
