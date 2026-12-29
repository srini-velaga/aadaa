import { describe as group, expect, it } from "vitest";
import {
  describe,
  has,
  readTarget,
  watchable,
  type Watched,
  type Watches,
} from "./model";
import { categories } from "../../(shell)/transactions/filters";

const watch: Watched = {
  id: "00000000-0000-0000-0000-000000000001",
  version: "1",
  name: "Dining",
  target: null,
  merchants: ["Corner Cafe #12"],
  merchant_keys: ["corner cafe"],
  categories: ["dining"],
  amount: "320",
  before: "350",
  change: "-30",
  left: null,
};
const report: Watches = {
  as_of: "2026-12-19T12:00:00Z",
  currency: "USD",
  period: "2026-12",
  start: "2026-12-01",
  partial: false,
  compared_until: "2026-11-19",
  watches: [],
};
const say = (changes: Partial<Watched>, of: Partial<Watches> = {}) =>
  describe({ ...watch, ...changes }, { ...report, ...of });

group("what a watch says", () => {
  it("tells what is left of a target, or how much is over", () => {
    expect(say({ target: "400", left: "80" })).toMatchObject({
      spent: "$320 of $400",
      note: "$80 left",
      over: false,
      share: 80,
    });
    expect(say({ amount: "420", target: "400", left: "-20" })).toMatchObject({
      spent: "$420 of $400",
      note: "$20 over",
      over: true,
      share: 100,
    });
    expect(
      say({ amount: "-5.50", target: "400", left: "405.50" }),
    ).toMatchObject({ spent: "-$5.50 of $400", share: 0 });
  });

  it("names the same days of the month before, or the whole month", () => {
    expect(say({}).note).toBe("$30 less than Nov 1 to 18");
    expect(
      say({ change: "12.50" }, { compared_until: "2026-12-01" }).note,
    ).toBe("$12.50 more than November");
    expect(say({ change: "0" }, { compared_until: "2026-12-01" }).note).toBe(
      "Same as November",
    );
    expect(
      say(
        {},
        {
          period: "2026-01",
          start: "2026-01-01",
          compared_until: "2026-01-01",
        },
      ).note,
    ).toBe("$30 less than December 2025");
  });

  it("never takes unknown for zero", () => {
    expect(say({ change: null }).note).toBe("Nothing earlier to compare");
    expect(say({ amount: null, target: "400" })).toEqual({
      spent: "No transactions",
      note: "",
    });
    expect(say({ merchants: [], categories: [], amount: null }).spent).toBe(
      "Nothing in it",
    );
  });
});

group("what a person fills in", () => {
  it.each([
    ["400", "400"],
    [" $1,250.50 ", "1250.50"],
    ["0", null],
    ["0.00", null],
    ["-5", null],
    ["1.005", null],
    ["12,50", null],
    ["10000000000", null],
    ["all of it", null],
  ])("reads the target %s", (text, amount) => {
    expect(readTarget(text)).toBe(amount);
  });

  it("knows what is watched already", () => {
    const named = (id: string, key: string) =>
      has(watch, { kind: "merchant", id, key });
    expect(named("CORNER CAFE #99", "corner cafe")).toBe(true);
    expect(named("dining", "dining")).toBe(false);
    expect(has(watch, { kind: "category", id: "dining" })).toBe(true);
  });

  it("offers only categories that count as spending", () => {
    const ids = watchable(categories).map(({ id }) => id);
    expect(ids).toContain("dining");
    expect(ids).not.toContain("income");
    expect(ids).not.toContain("transfer");
  });
});
