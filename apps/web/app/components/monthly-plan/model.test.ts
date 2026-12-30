import { expect, it } from "vitest";
import {
  leftOut,
  less,
  linesOf,
  listed,
  monthName,
  result,
  shortfalls,
  whyMissing,
  type MonthlyPlan,
} from "./model";

const row = (id: string, amount: string, merchant = "Green Grocer") => ({
  id,
  account_id: "card",
  posted_on: "2027-01-04",
  merchant,
  amount,
  currency: "USD",
});
const plan = (changes: Partial<MonthlyPlan> = {}): MonthlyPlan => ({
  as_of: "2027-01-10T12:00:00Z",
  month: "2027-01-01",
  until: "2027-01-31",
  currency: "USD",
  checked_on: "2027-01-03",
  no_income: false,
  remaining: "2000.00",
  missing: [],
  income: {
    amount: "6000",
    posted: "3000",
    transactions: [row("pay", "3000", "ACME")],
    expected: "3000",
    paydays: [
      {
        id: "payday",
        name: "ACME",
        due_on: "2027-01-15",
        amount: "3000",
        about: false,
        late: false,
      },
    ],
  },
  spent: {
    amount: "1500",
    transactions: [row("shop", "-1540"), row("back", "40")],
  },
  bills_due: {
    amount: "1800",
    bills: [
      {
        id: "rent",
        name: "Oak Homes",
        due_on: "2027-01-08",
        amount: "1800",
        about: true,
        late: true,
      },
    ],
  },
  savings: {
    amount: "700",
    goals: [
      { id: "fund", name: "Emergency fund", amount: "700", added: "300" },
    ],
  },
  late_pay: [],
  stopped_pay: [],
  paused_pay: [],
  missed_bills: [],
  unconfirmed_pay: [],
  silent_banks: [],
  pending: [],
  to_review: 0,
  cards_to_review: 0,
  other_currency: 0,
  planned: [],
  warnings: [],
  incomplete: false,
  shortfalls: [],
  covers: {
    paydays: ["ACME"],
    bills: ["Oak Homes"],
    goals: [],
    paused_goals: [],
    idle_goals: [],
  },
  ...changes,
});

it("shows the four lines with what each of them adds up", () => {
  const lines = linesOf(plan());
  expect(lines.map(({ name, amount }) => `${name} ${amount}`)).toEqual([
    "Planned income $6,000.00",
    "Spent so far -$1,500.00",
    "Bills still due -$1,800.00",
    "Savings reserved -$700.00",
  ]);
  const [income, spent, bills, savings] = lines.map(({ groups }) => groups);
  expect(income.map(({ title, sum }) => `${title} ${sum}`)).toEqual([
    "Posted $3,000.00",
    "Still expected $3,000.00",
  ]);
  expect(spent[0].rows.map(({ amount }) => amount)).toEqual([
    "-$1,540.00",
    "+$40.00",
  ]);
  expect(bills[0].rows[0]).toMatchObject({
    note: "Was due Jan 8, about",
    amount: "-$1,800.00",
  });
  expect(savings[0].rows[0].note).toBe("$300.00 added");
  expect(monthName(plan().month)).toBe("January");
});

it("says when it is over plan, and nothing while there is no amount", () => {
  expect(result(plan())).toEqual({ over: false, amount: "2000.00" });
  expect(result(plan({ remaining: "-150.00" }))).toEqual({
    over: true,
    amount: "150.00",
  });
  expect(result(plan({ remaining: "0" }))?.over).toBe(false);
  expect(result(plan({ remaining: null }))).toBeNull();
});

it("adds what came back instead of taking it off", () => {
  expect([less("0"), less("0.00"), less("5"), less("-40")]).toEqual([
    "$0.00",
    "$0.00",
    "-$5.00",
    "+$40.00",
  ]);
});

it("says why there is no amount", () => {
  expect(whyMissing(plan())).toEqual([]);
  const missing = whyMissing(
    plan({
      missing: ["payday", "pay_stopped", "bank_news"],
      stopped_pay: ["ACME", ""],
      silent_banks: [
        { id: "a", name: "First Bank", heard_on: "2027-01-03" },
        { id: "b", name: null, heard_on: null },
      ],
    }),
  );
  expect(missing).toHaveLength(4);
  expect(missing[1]).toContain("ACME and Unknown did not arrive");
  expect(missing[2]).toBe("First Bank has sent nothing since Jan 3.");
  expect(missing[3]).toBe("A bank has not sent anything yet.");
});

it("names an account that falls below zero", () => {
  const one = {
    account_id: "main",
    below_zero_on: "2027-01-12",
    recovers_on: "2027-01-15",
    below_again_on: null,
  };
  const again = { ...one, below_again_on: "2027-01-20" };
  const accounts = [{ id: "main", name: "Everyday" }] as unknown as Parameters<
    typeof shortfalls
  >[1];
  expect(
    shortfalls(
      plan({ shortfalls: [one, again, { ...one, recovers_on: null }] }),
      accounts,
    ),
  ).toEqual([
    "Everyday is expected to fall below zero on Jan 12, until Jan 15.",
    "Everyday is expected to fall below zero on Jan 12, until Jan 15, and again on Jan 20.",
    "Everyday is expected to fall below zero on Jan 12 and stays there for the next 30 days.",
  ]);
  expect(shortfalls(plan({ shortfalls: [one] }), null)[0]).toContain(
    "A cash account is",
  );
});

it("names what does not count", () => {
  expect(leftOut(plan())).toEqual([]);
  const notes = leftOut(
    plan({
      late_pay: [
        { id: "p", name: "ACME", late_on: "2027-01-08", amount: "500" },
        { id: "p", name: "ACME", late_on: "2027-01-15", amount: "500" },
      ],
      unconfirmed_pay: ["Side job"],
      pending: [row("a", "-10.10"), row("b", "-20.20")],
      to_review: 1,
      cards_to_review: 2,
      incomplete: true,
    }),
  );
  expect(notes).toHaveLength(6);
  expect(notes[0]).toBe(
    "ACME, $1,000.00, was due Jan 8 and Jan 15. It counts once it arrives.",
  );
  expect(notes[1]).toContain("Side job seems to pay regularly.");
  expect(notes[2]).toBe(
    "2 pending charges, $30.30, count as spent once posted.",
  );
  expect(notes[3]).toBe("1 transaction needs review before it counts.");
  expect(notes[4]).toContain("2 cards are paid from here");
});

it("shortens long lists of names", () => {
  expect(listed([])).toBe("");
  expect(listed(["A"])).toBe("A");
  expect(listed(["A", "B", "C", "D"])).toBe("A, B, C and D");
  expect(listed(["A", "B", "C", "D", "E"])).toBe("A, B, C and 2 more");
});

it("names what does not count any more", () => {
  const rent = { id: "r", name: "Oak Homes", due_on: "2027-01-05" };
  expect(
    leftOut(
      plan({
        paused_pay: ["ACME"],
        missed_bills: [
          { ...rent, amount: "1700", closed: false },
          ...["04", "11", "18"].map((day) => ({
            id: "piano",
            name: "Piano School",
            due_on: `2027-01-${day}`,
            amount: "50.10",
            closed: true,
          })),
        ],
        planned: [{ id: "tax", due_on: "2027-01-28", amount: "1200" }],
        covers: {
          paydays: [],
          bills: [],
          goals: [],
          paused_goals: [],
          idle_goals: ["Trip"],
        },
        other_currency: 2,
      }),
    ),
  ).toEqual([
    "ACME is paused, so no pay is expected from there.",
    "Oak Homes did not come as expected, so $1,700.00 for Jan 5 is not taken off.",
    "Piano School is in a closed account, so $150.30 for Jan 4, Jan 11 and Jan 18 is not taken off.",
    "Your planned payment of $1,200.00 for Jan 28 counts as spent once posted.",
    "Nothing is reserved this month for Trip.",
    "2 transactions are not in dollars.",
  ]);
});
