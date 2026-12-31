import { expect, it } from "vitest";
import type { Recurring } from "../overview/payments";
import { billsSoon } from "./upcoming";

const list = (from?: string) =>
  ({
    as_of: "2026-06-15T12:00:00Z",
    upcoming_from: from,
    payments: [
      { id: "phone", last_on: "2025-12-20" },
      { id: "gym", last_on: "2025-12-01" },
    ],
    upcoming: [
      { id: "phone", due_on: "2026-01-18" },
      { id: "gym", due_on: "2026-01-30" },
      { id: "phone", due_on: "2026-01-31" },
      { id: "unknown", due_on: "2026-01-01" },
    ],
  }) as unknown as Recurring;
const days = (...asked: Parameters<typeof billsSoon>) =>
  billsSoon(...asked).map(({ due }) => due.due_on);

it("counts 30 days from the day of the list", () => {
  expect(days(list("2025-12-31"), true)).toEqual(["2026-01-18", "2026-01-30"]);
});
it("knows what is late once it knows the day", () => {
  const late = (from?: string) =>
    billsSoon(list(from)).map((each) => each.late);
  expect(late("2026-01-19")).toEqual([true, false, false]);
  expect(late("2026-01-18")).toEqual([false, false, false]);
  expect(late()).toEqual([false, false, false]);
});
it("comes close to the day of the demo with an older API", () => {
  expect(days(list(), true)).toEqual(["2026-01-18"]);
  expect(days(list())).toHaveLength(3);
  expect(days({ ...list(), payments: [] }, true)).toEqual([]);
});
