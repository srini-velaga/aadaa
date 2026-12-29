import { expect, it } from "vitest";
import {
  bothDays,
  changePayday,
  chooseOtherDay,
  choosePayDay,
  choosePayRhythm,
  comingSkips,
  confirmed,
  editSuggestion,
  expectAgain,
  newPayday,
  often,
  otherDays,
  readPayday,
  resume,
  setDays,
  skipNext,
  status,
  stored,
  tickDeposit,
  undoPayday,
  type Payday,
  type PaydayPreview,
  type PaydaySource,
  type PaydaySuggestion,
} from "./draft";

const row = (id: string, posted_on: string) => ({
  id,
  account_id: "checking",
  posted_on,
  merchant: "ACME PAYROLL",
  amount: "1500.00",
  currency: "USD",
});
const deposits = [row("c", "2026-12-22"), row("b", "2026-12-08")];
const payday: Payday = {
  id: "payday",
  account_id: "checking",
  name: "ACME PAYROLL",
  rhythm: "every_two_weeks",
  month_days: [],
  varies: false,
  expected: "1500.00",
  state: "expected",
  next_on: "2027-01-05",
  following: "2027-01-05",
  late_on: null,
  amount: null,
  typed_amount: null,
  due_on: "2026-12-22",
  paused_on: null,
  skipped: [],
  open_skips: [],
  picked: ["b", "a"],
  all_deposits: ["a", "b", "c"],
  not_deposits: ["other"],
  deposits,
};
const preview: PaydayPreview = {
  payday: { ...payday, due_on: "2027-01-05" },
  matches: deposits.map((each) => ({ ...each, picked: true })),
  others: [row("bonus", "2026-12-24")],
};
const suggestion: PaydaySuggestion = {
  account_id: "checking",
  name: "ACME PAYROLL",
  rhythm: "every_two_weeks",
  other_rhythm: null,
  next_on: "2027-01-05",
  month_days: [],
  varies: false,
  expected: "1500.00",
  deposits,
  not_deposits: ["bonus"],
};

it("confirms a suggestion as it is, or starts the form from it", () => {
  expect(confirmed(suggestion)).toMatchObject({
    deposits: ["c", "b"],
    not_deposits: ["bonus"],
    rhythm: "every_two_weeks",
    next_on: "2027-01-05",
    amount: null,
  });
  expect(editSuggestion(suggestion)).toMatchObject({
    nextOn: "2027-01-05",
    notDeposits: ["bonus"],
  });
  // Another rhythm has other days, which the API works out.
  expect(editSuggestion(suggestion, "twice_a_month")).toMatchObject({
    rhythm: "twice_a_month",
    nextOn: null,
    monthDays: null,
  });
});

it("saves what is ticked, the newest first", () => {
  const draft = newPayday("b");
  expect(readPayday(draft, preview)).toEqual({
    deposits: ["c", "b"],
    not_deposits: [],
    rhythm: "every_two_weeks",
    next_on: "2027-01-05",
    month_days: [],
    varies: false,
    amount: null,
    paused_on: null,
    skipped: [],
  });
  const many = Array.from({ length: 200 }, (_, i) => `old ${i}`);
  const all = readPayday({ ...draft, deposits: many }, preview)!.deposits;
  expect(all).toHaveLength(200);
  expect(all.slice(0, 3)).toEqual(["c", "b", "old 0"]);
  expect(readPayday({ ...draft, nextOn: "" }, preview)).toBeNull();
  expect(readPayday({ ...draft, amount: "soon" }, preview)).toBeNull();
  expect(readPayday({ ...draft, amount: "$1,650" }, preview)?.amount).toBe(
    "1650",
  );
});

it("keeps a pause and the skipped days that are still to come", () => {
  const before = {
    ...payday,
    paused_on: "2026-12-29",
    skipped: ["2027-01-05", "2027-01-19"],
  };
  expect(readPayday(changePayday(before), preview, before)).toMatchObject({
    paused_on: "2026-12-29",
    skipped: ["2027-01-19"],
  });
});

it("asks for another day unless the owner chose it", () => {
  const start = changePayday(payday);
  expect(start.deposits).toEqual(["c", "b", "a"]);
  expect(choosePayRhythm(start, "monthly").nextOn).toBeNull();
  const chosen = choosePayDay(start, "2027-01-06");
  expect(choosePayRhythm(chosen, "monthly").nextOn).toBe("2027-01-06");
  // The payday that was due can be one that is ticked.
  expect(tickDeposit(start, preview, "bonus")?.nextOn).toBeNull();
  expect(tickDeposit(start, preview, "b")?.nextOn).toBe("2027-01-05");
  const last = { ...newPayday("c"), notDeposits: ["b"] };
  expect(tickDeposit(last, preview, "c")).toBeNull();
});

it("keeps an amount that has already found its deposit", () => {
  const arrived = { ...payday, typed_amount: "5000.00" };
  expect(skipNext(arrived, "2027-01-19").amount).toBe("5000.00");
  expect(stored(arrived).amount).toBe("5000.00");
  // It is not meant for the days after a pause.
  expect(resume({ ...arrived, paused_on: "2026-12-28" }).amount).toBeNull();
  expect(changePayday(arrived).amount).toBeNull();
});

it("keeps older deposits that are not listed", () => {
  const many = { ...payday, all_deposits: ["a", "b", "c", "old"] };
  const kept = ["c", "b", "a", "old"];
  expect(resume(many).deposits).toEqual(kept);
  expect(changePayday(many).deposits).toEqual(kept);
});

it("changes one thing about what is stored", () => {
  const skipped = skipNext(payday, "2027-01-05");
  // The day that was saved stays, so that no payday moves.
  expect(skipped).toMatchObject({
    next_on: "2026-12-22",
    deposits: ["b", "a"],
    skipped: ["2027-01-05"],
  });
  const now = {
    ...payday,
    skipped: ["2026-12-08", "2027-01-05"],
    open_skips: ["2027-01-05"],
  };
  expect(comingSkips(now, "2026-12-29")).toEqual(["2027-01-05"]);
  expect(expectAgain(now, "2027-01-05").skipped).toEqual(["2026-12-08"]);
  expect(resume({ ...payday, paused_on: "2026-12-01" })).toMatchObject({
    next_on: "2027-01-05",
    paused_on: null,
    deposits: ["c", "b", "a"],
  });
});

it("can expect a skipped day again after a pause", () => {
  const paused = {
    ...payday,
    paused_on: "2026-12-29",
    skipped: ["2027-01-05"],
    open_skips: ["2027-01-05"],
    following: "2027-01-19",
  };
  const again = resume(paused, "2026-12-29");
  expect(again).toMatchObject({
    next_on: "2027-01-05",
    skipped: ["2027-01-05"],
  });
  // One that was paid all the same is over.
  const paid = { ...paused, open_skips: [] };
  expect(resume(paid, "2026-12-29").next_on).toBe("2027-01-19");
  // The day can have ended here before it has for the server.
  expect(comingSkips(paused, "2027-01-06")).toEqual([]);
});

it("keeps a payday late while something else changes", () => {
  const late = { ...payday, state: "late", late_on: "2026-12-22" } as const;
  expect(changePayday(late).nextOn).toBe("2026-12-22");
});

it("keeps both days of the month that the owner chose", () => {
  const draft = { ...newPayday("c"), rhythm: "twice_a_month" as const };
  const days = { next: 30, other: 15 };
  const chosen = chooseOtherDay(draft, days, "2026-12-30");
  // Without it, another suggestion would not go with the two days.
  expect(chooseOtherDay(newPayday("c"), days, "2026-12-30")).toEqual(chosen);
  expect(chosen).toMatchObject({ nextOn: "2026-12-30", monthDays: [15, 30] });
  expect(tickDeposit(chosen, preview, "bonus")).toMatchObject({
    nextOn: "2026-12-30",
    monthDays: [15, 30],
  });
});

it("keeps the other payday when the next one moves", () => {
  const start = chooseOtherDay(
    newPayday("c"),
    { next: 15, other: 28 },
    "2027-01-15",
  );
  // The API works out which one it takes the place of.
  const moved = choosePayDay(start, "2027-01-14");
  expect(moved.monthDays).toEqual([15, 28]);
  expect(setDays(moved)).toBeNull();
  expect(setDays(choosePayDay(start, "2027-02-28"))).toEqual([15, 28]);
  expect(setDays(start)).toEqual([15, 28]);
});

it("knows the other payday of the month", () => {
  expect(bothDays("2027-02-28", [15, 31])).toEqual({ next: 31, other: 15 });
  expect(bothDays("2027-02-15", [15, 31])).toEqual({ next: 15, other: 31 });
  expect(bothDays("2027-02-15", [])).toBeNull();
  expect(otherDays(15)).toEqual([1, 2, 3, 4, 5, 25, 26, 27, 28, 29, 30, 31]);
});

it("says how often, and why nothing is expected", () => {
  const twice = { rhythm: "twice_a_month", month_days: [15, 31] } as const;
  expect(often({ ...twice, month_days: [...twice.month_days] })).toBe(
    "Twice a month, on the 15th and last day",
  );
  expect(status(payday)).toBe("Next Jan 5");
  const tonight = { ...payday, late_on: "2027-01-05", next_on: "2027-01-19" };
  expect(status(tonight)).toBe("Expected Jan 5, next Jan 19");
  expect(status({ ...payday, state: "late", late_on: "2026-12-22" })).toBe(
    "Not here since Dec 22, next Jan 5",
  );
  expect(status({ ...payday, state: "stopped", next_on: null })).toBe(
    "Stopped, last came Dec 22",
  );
});

it("leaves a deposit with the payday that has it since", async () => {
  const saved: unknown[] = [];
  const source = {
    save: async (input: unknown) => {
      saved.push(input);
      return { ok: true };
    },
  } as unknown as PaydaySource;
  const other = {
    ...payday,
    id: "other",
    all_deposits: payday.picked.slice(1),
  };
  await undoPayday(source, payday, [payday, other]);
  expect(saved).toEqual([
    {
      id: payday.id,
      payday: { ...stored(payday), deposits: payday.picked.slice(0, 1) },
    },
  ]);
  const all = { ...other, all_deposits: payday.picked };
  expect(await undoPayday(source, payday, [all])).toMatchObject({ ok: false });
  expect(saved).toHaveLength(1);
});
