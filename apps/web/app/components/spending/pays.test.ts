import { expect, it } from "vitest";
import type { Period } from "../cash-flow-view/model";
import type { AccountNames } from "../overview/coverage";
import { pays, spendingOf } from "./pays";

const accounts = [
  { id: "card", kind: "credit_card" },
  { id: "savings", kind: "savings" },
  { id: "house", kind: "other_asset" },
] as unknown as AccountNames;

it("tells which accounts spending comes from", () => {
  expect(pays("card", accounts)).toBe(true);
  expect(pays("house", accounts)).toBe(false);
  expect(pays("other", accounts)).toBeUndefined();
  expect(pays("card", null)).toBeUndefined();
});
it("names no savings account as a gap in what was spent", () => {
  const late = ["card", "savings", "other"].map((account_id) => ({
    account_id,
    first: "2026-12-29",
  }));
  const ids = (of: AccountNames) =>
    spendingOf({ late } as unknown as Period, of).late?.map(
      ({ account_id }) => account_id,
    );
  expect(ids(accounts)).toEqual(["card", "other"]);
  expect(ids(null)).toHaveLength(3);
});
