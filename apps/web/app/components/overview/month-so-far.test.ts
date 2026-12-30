import { expect, it } from "vitest";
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
