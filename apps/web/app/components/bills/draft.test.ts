import { expect, it, vi } from "vitest";
import type { Payment } from "../overview/payments";
import {
  changeBill,
  chooseDay,
  chooseRhythm,
  included,
  newBill,
  readAmount,
  readSchedule,
  tick,
  undoBill,
  stopBill,
  type BillPreview,
  type BillSource,
} from "./draft";

const row = (id: string) => ({
  id,
  account_id: "checking",
  posted_on: "2026-12-12",
  merchant: "Synthetic Power",
  amount: "-140.00",
  currency: "USD",
});
const payment: Payment = {
  id: "first",
  name: "Synthetic Power",
  category: "utilities",
  rhythm: "monthly",
  amount: "140.00",
  amount_before: null,
  varies: true,
  expected: "140.00",
  last_on: "2026-12-12",
  next_on: "2027-01-12",
  stopped: false,
  dropped: false,
  a_month: "140.00",
  a_year: "1680.00",
  transactions: [row("c"), row("b"), row("a")],
  schedule: null,
};
const preview: BillPreview = {
  payment,
  matches: ["c", "b", "a"].map((id) => ({ ...row(id), picked: id === "c" })),
  others: [row("other")],
};
const own: Payment = {
  ...payment,
  id: "schedule",
  varies: false,
  schedule: {
    payments: ["c"],
    // Only the newest are in the list of its transactions.
    all_payments: ["a", "b", "c", "oldest"],
    not_payments: ["other"],
    due_on: "2027-01-12",
    amount: "140.00",
    stopped_on: null,
    month_day: 31,
  },
};

it("takes what is suggested, and what the owner chose instead", () => {
  const draft = newBill("c");
  expect(readSchedule(draft, preview)).toEqual({
    payments: ["c", "b", "a"],
    not_payments: [],
    rhythm: "monthly",
    next_on: "2027-01-12",
    varies: true,
    amount: null,
    stopped_on: null,
    month_day: null,
  });
  // The day that is meant comes with the day that was worked out.
  const again = { ...preview, payment: own };
  expect(readSchedule(draft, again)?.month_day).toBe(31);
  expect(
    readSchedule(chooseDay(draft, "2027-02-28"), again)?.month_day,
  ).toBeNull();
  const fixed = { ...draft, varies: false, amount: "$1,250.5" };
  expect(readSchedule(fixed, preview)?.amount).toBe("1250.5");
  expect(readSchedule({ ...fixed, amount: "soon" }, preview)).toBeNull();
  expect(readSchedule({ ...draft, nextOn: "" }, preview)).toBeNull();
  // A typed amount says nothing about a bill that varies.
  expect(
    readSchedule({ ...draft, varies: true, amount: "soon" }, preview)?.amount,
  ).toBeNull();
});

it("saves the newest payments when there are too many", () => {
  const many = Array.from({ length: 200 }, (_, i) => `old ${i}`);
  const draft = { ...newBill("c"), payments: many };
  const { payments } = readSchedule(draft, preview)!;
  expect(payments).toHaveLength(200);
  expect(payments.slice(0, 4)).toEqual(["c", "b", "a", "old 0"]);
});

it("reads only prices above zero, to the cent", () => {
  for (const typed of ["", "0", "0.00", "-5", "1.234", "1e3", "five"])
    expect(readAmount(typed)).toBeNull();
  expect(readAmount(" $142.80 ")).toBe("142.80");
});

it("adds and takes out payments, and keeps at least one", () => {
  let draft = newBill("c");
  draft = tick(draft, preview, "other")!;
  expect(included(draft, preview)).toEqual(new Set(["c", "b", "a", "other"]));
  draft = tick(draft, preview, "other")!;
  expect(draft).toMatchObject({ payments: ["c"], notPayments: ["other"] });
  // Another one that fits says whom the bill is from.
  draft = tick(draft, preview, "c")!;
  expect(draft).toMatchObject({ payments: ["b"], notPayments: ["other", "c"] });
  draft = tick(draft, preview, "a")!;
  expect(tick(draft, preview, "b")).toBeNull();
  draft = tick(draft, preview, "c")!;
  expect(draft).toMatchObject({
    payments: ["b", "c"],
    notPayments: ["other", "a"],
  });
});

it("starts a change from what there is", () => {
  expect(changeBill(payment)).toEqual({
    id: null,
    payments: ["c", "b", "a"],
    notPayments: [],
    rhythm: "monthly",
    nextOn: "2027-01-12",
    varies: true,
    amount: null,
    monthDay: null,
    dayChosen: false,
  });
  expect(changeBill(own)).toMatchObject({
    id: "schedule",
    payments: ["c"],
    notPayments: ["other"],
    amount: "140.00",
    monthDay: 31,
  });
  // A later payment took the place of the typed amount.
  expect(changeBill({ ...own, expected: "150.00" }).amount).toBeNull();
});

it("asks for another day when the payment that was due is added", () => {
  const start = changeBill(own);
  const late = { ...row("late"), posted_on: "2026-12-20" };
  const found = { ...preview, payment: own, others: [row("other"), late] };
  expect(tick(start, found, "late")).toMatchObject({
    nextOn: null,
    monthDay: null,
  });
  // An older one says nothing about the next day.
  const old = { ...found, others: [{ ...late, posted_on: "2026-10-12" }] };
  expect(tick(start, old, "late")).toMatchObject({
    nextOn: "2027-01-12",
    monthDay: 31,
  });
  expect(chooseRhythm(start, "yearly").nextOn).toBeNull();
  const chosen = chooseDay(start, "2027-01-15");
  expect(chosen.monthDay).toBeNull();
  expect(chooseRhythm(chosen, "yearly").nextOn).toBe("2027-01-15");
  expect(tick(chosen, found, "late")?.nextOn).toBe("2027-01-15");
});

it("stops a schedule, and puts back what a change replaced", async () => {
  const sent: unknown[] = [];
  const source = {
    save: async (input) => (sent.push(input), { ok: false, error: "" }),
    remove: async (id) => (sent.push(id), { ok: false, error: "" }),
  } as BillSource;
  // Also those that joined by themselves, and the older ones that the list leaves out,
  // so that none is lost to another schedule.
  const before = {
    payments: ["c", "b", "a", "oldest"],
    not_payments: ["other"],
    rhythm: "monthly",
    next_on: "2027-01-12",
    varies: false,
    amount: "140.00",
    stopped_on: null,
    month_day: 31,
  };
  vi.useFakeTimers({ now: new Date(2026, 11, 29, 23) });
  void stopBill(source, own);
  vi.useRealTimers();
  void undoBill(source, "schedule", own);
  void undoBill(source, "schedule", payment);
  void undoBill(source, "schedule");
  expect(sent).toEqual([
    { id: "schedule", schedule: { ...before, stopped_on: "2026-12-29" } },
    { id: "schedule", schedule: before },
    "schedule",
    "schedule",
  ]);
  expect(stopBill(source, payment)).toBeNull();
  // What another schedule took since stays there, or nothing could be put back.
  const other = {
    ...own,
    id: "another",
    schedule: { ...own.schedule!, all_payments: ["b", "oldest"] },
  };
  void undoBill(source, "schedule", own, [own, other, payment]);
  expect(sent.at(-1)).toEqual({
    id: "schedule",
    schedule: { ...before, payments: ["c", "a"] },
  });
  const all = { ...other.schedule, all_payments: before.payments };
  sent.length = 0;
  expect(
    await undoBill(source, "schedule", own, [{ ...other, schedule: all }]),
  ).toMatchObject({ ok: false, error: expect.stringContaining("Another") });
  expect(sent).toEqual([]);
});
