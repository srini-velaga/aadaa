import { expect, it } from "vitest";
import {
  editGoal,
  explain,
  monthlyText,
  newGoal,
  readGoal,
  readProgress,
  share,
  startMonths,
  stateText,
  storedGoal,
  thisMonth,
  type Goal,
} from "./model";

const goal = (changes: Partial<Goal> = {}): Goal => ({
  id: "fund",
  name: "Emergency fund",
  target: "6000",
  start_amount: "3000",
  starts_on: "2026-01-01",
  due_on: "2026-06-30",
  monthly: null,
  paused: false,
  state: "active",
  saved: "3000",
  missing: "3000",
  months: 6,
  suggested: "500.00",
  last_amount: "500.00",
  this_month: { amount: "500.00", added: "0", left: "500.00" },
  progress: [],
  ...changes,
});
const MONTH = "2026-01-01";

it("shows how the date and the progress lead to the amount", () => {
  expect(stateText(goal())).toBe("$3,000.00 of $6,000.00, by June 2026");
  expect(monthlyText(goal(), MONTH)).toBe("500.00");
  expect(explain(goal(), MONTH)).toEqual([
    "$3,000.00 is missing and 6 months count, until June 2026. That is $500.00 a month.",
  ]);
  const uneven = goal({
    missing: "1000",
    months: 3,
    suggested: "333.34",
    last_amount: "333.32",
  });
  expect(explain(uneven, MONTH)[0]).toContain(
    "$333.34 a month, and $333.32 in the last one.",
  );
  expect(explain(goal({ months: 1 }), MONTH)[0]).toContain("1 month counts");
  // This month does not count once something was added in it.
  const added = { amount: "500", added: "500", left: "0" };
  expect(explain(goal({ months: 5, this_month: added }), MONTH)[0]).toContain(
    "and 5 more months count",
  );
  const part = { amount: "500", added: "200", left: "300" };
  expect(explain(goal({ months: 5, this_month: part }), MONTH)[0]).toContain(
    "a month if you add nothing else this month.",
  );
  expect(explain(goal({ starts_on: "2026-02-01" }), MONTH)[1]).toBe(
    "It starts in February 2026.",
  );
});

it("says what a goal needs when there is no suggestion", () => {
  const none = { months: null, suggested: null, last_amount: null };
  const open = goal({ ...none, due_on: null });
  expect(explain(open, MONTH)[0]).toContain("Add a date");
  expect(explain({ ...open, monthly: "200" }, MONTH)).toEqual([
    "$3,000.00 is missing.",
    "You set $200.00 a month yourself.",
  ]);
  const passed = goal({ ...none, months: 0, state: "overdue" });
  expect(explain(passed, "2026-07-01")[0]).toContain("Choose a new date");
  expect(stateText(passed)).toContain("needs a new date");
  const reached = goal({ ...none, state: "reached", missing: "0" });
  expect(explain(reached, MONTH)).toHaveLength(1);
  expect(monthlyText(reached, MONTH)).toBeNull();
  const paused = goal({ state: "paused", paused: true });
  expect(explain(paused, MONTH).at(-1)).toContain("while it is paused");
  expect(monthlyText(paused, MONTH)).toBeNull();
  // The owner's own amount is never more than what is missing.
  const own = (missing: string, added = "0", starts_on = MONTH) =>
    monthlyText(
      goal({
        monthly: "500.00",
        starts_on,
        missing,
        this_month: { amount: added, added, left: "0" },
      }),
      MONTH,
    );
  expect(own("3000")).toBe("500.00");
  expect(own("100")).toBe("100.00");
  expect(own("60", "40")).toBe("100.00");
  // What is added before the first month is no part of one.
  expect(own("5950", "50", "2026-02-01")).toBe("500.00");
  expect(own("100", "50", "2026-02-01")).toBe("100.00");
  // Some of the last month's amount is still to come.
  const last = goal({
    ...none,
    months: 0,
    this_month: { amount: "3000", added: "100", left: "2900" },
  });
  expect(explain(last, MONTH)[0]).toContain("No other month is left");
  expect(monthlyText(last, MONTH)).toBe("3000");
});

it("counts what was added this month once", () => {
  const month = (amount: string, added: string, left: string) =>
    thisMonth(goal({ this_month: { amount, added, left } }));
  expect(month("500", "0", "500")).toBe("$500.00 to set aside this month.");
  expect(month("500", "200", "300")).toBe(
    "$200.00 added this month, $300.00 to go.",
  );
  expect(month("500", "500", "0")).toBe("$500.00 added this month.");
  expect(month("0", "0", "0")).toBeNull();
});

it("fills the bar only once the goal is reached", () => {
  expect(share(goal())).toBe(50);
  expect(share(goal({ saved: "5999.99" }))).toBe(99);
  expect(share(goal({ saved: "9000" }))).toBe(100);
});

it("starts next month from the 16th on", () => {
  expect(newGoal("2026-12-15").startsOn).toBe("2026-12-01");
  expect(newGoal("2026-12-16").startsOn).toBe("2027-01-01");
  expect(startMonths("2027-01-01", "2026-12-16")[0]).toBe("2026-12-01");
  expect(startMonths("2026-03-01", "2026-12-16").slice(0, 2)).toEqual([
    "2026-03-01",
    "2026-12-01",
  ]);
});

it("checks a goal before it is sent", () => {
  const today = "2026-01-10";
  const draft = { ...editGoal(goal()), name: "  Emergency   fund " };
  expect(readGoal(draft, {}, today).goal).toEqual({
    ...storedGoal(goal()),
    target: "6000.00",
    start_amount: "3000.00",
  });
  const read = (changes: object, stored = {}) =>
    readGoal({ ...draft, ...changes }, stored, today);
  for (const start of ["", "0", "$0.00"])
    expect(read({ start }).goal?.start_amount).toBe("0");
  expect(read({ dueOn: "", monthly: "" }).goal).toMatchObject({
    due_on: null,
    monthly: null,
  });
  expect(read({ name: " " }).problems.name).toBeTruthy();
  expect(read({ target: "0" }).problems.target).toBeTruthy();
  expect(read({ start: "-5" }).problems.start).toBeTruthy();
  expect(read({ monthly: "lots" }).problems.monthly).toBeTruthy();
  expect(read({ startsOn: "2026-07-01" }).problems.dueOn).toBeTruthy();
  expect(read({ dueOn: "2026-01-09" }).goal).toBeNull();
  // One that has passed stays while something else is changed.
  const passed = { dueOn: "2026-01-09", startsOn: "2026-01-01" };
  expect(read(passed, { due: "2026-01-09", paused: true }).goal).toMatchObject({
    due_on: "2026-01-09",
    paused: true,
  });
});

it("takes out only what is there", () => {
  const draft = { out: true, amount: "3,000", madeOn: "2026-01-10" };
  const read = (changes: object) =>
    readProgress({ ...draft, ...changes }, "3000", "2026-01-10");
  expect(read({}).progress).toEqual({ amount: "-3000", made_on: "2026-01-10" });
  expect(read({ out: false, amount: "9000" }).progress?.amount).toBe("9000");
  expect(read({ amount: "3000.01" }).problems.amount).toContain("only $3,000");
  expect(read({ amount: "" }).problems.amount).toBeTruthy();
  expect(read({ madeOn: "2026-01-11" }).problems.madeOn).toBeTruthy();
  expect(read({ madeOn: "" }).progress).toBeNull();
  expect(read({ madeOn: "0026-01-10" }).problems.madeOn).toBeTruthy();
});
