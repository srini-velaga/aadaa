import { expect, it } from "vitest";
import {
  canPayFrom,
  canPayTo,
  daysOf,
  drawSteps,
  editPlan,
  GONE,
  HEIGHT,
  headline,
  holdsCash,
  leftOut,
  missed,
  missedText,
  movementName,
  movementNote,
  planName,
  readPlan,
  unseen,
  withheldText,
  type AccountAhead,
  type Accounts,
  type CashAhead,
  type Movement,
  type Planned,
} from "./model";

const account = (kind: string, changes: object = {}) =>
  ({
    id: kind,
    name: `My ${kind}`,
    kind,
    currency: "USD",
    archived_at: null,
    ...changes,
  }) as NonNullable<Accounts>[number];
const accounts = [account("checking"), account("credit_card")];

const movement = (changes: Partial<Movement>): Movement => ({
  id: "1",
  kind: "bill",
  day: "2026-01-01",
  due_on: "2026-01-01",
  amount: "-2200",
  name: "Rent",
  about: false,
  late: false,
  other_account_id: null,
  ...changes,
});

/** The example of the ticket: rent, a card payment, then pay. */
const example = (changes: Partial<AccountAhead> = {}): AccountAhead => ({
  account_id: "checking",
  withheld: null,
  balance_on: "2025-12-31",
  balance: "3200",
  today: "3200",
  since: [],
  days: [
    { day: "2025-12-31", balance: "3200" },
    { day: "2026-01-01", balance: "1000" },
    { day: "2026-01-02", balance: "1000" },
    { day: "2026-01-03", balance: "-400" },
    { day: "2026-01-04", balance: "-400" },
    { day: "2026-01-05", balance: "3100" },
  ],
  movements: [
    movement({}),
    movement({
      id: "2",
      kind: "planned",
      day: "2026-01-03",
      due_on: "2026-01-03",
      amount: "-1400",
      name: "",
      other_account_id: "credit_card",
    }),
    movement({
      id: "3",
      kind: "pay",
      day: "2026-01-05",
      due_on: "2026-01-05",
      amount: "3500",
      name: "Payroll",
    }),
  ],
  lowest: { day: "2026-01-03", balance: "-400" },
  below_zero_on: "2026-01-03",
  recovers_on: "2026-01-05",
  pending_in: [],
  late_pay: [],
  unconfirmed_pay: [],
  incomplete: false,
  ...changes,
});

it("leads with the lowest day, and when it is above zero again", () => {
  expect(headline(example())).toEqual({
    label: "Lowest on Jan 3",
    amount: "-400",
    note: "Below zero from Jan 3, and back on Jan 5",
  });
  expect(headline(example({ recovers_on: null }))?.note).toBe(
    "Below zero from Jan 3, for the rest of the 30 days",
  );
  expect(
    headline(
      example({
        lowest: { day: "2025-12-31", balance: "-5" },
        below_zero_on: "2025-12-31",
      }),
    ),
  ).toMatchObject({
    label: "Lowest today",
    note: "Below zero today, and back on Jan 5",
  });
  expect(
    headline(example({ below_zero_on: null, recovers_on: null }))?.note,
  ).toBeNull();
  expect(headline(example({ today: null, lowest: null }))).toBeNull();
  // Being back does not hide that it happens again.
  const days = [
    ...example().days,
    { day: "2026-01-20", balance: "-900" },
    { day: "2026-01-21", balance: "-950" },
  ];
  expect(headline(example({ days }))?.note).toBe(
    "Below zero from Jan 3, back on Jan 5, and below zero again from Jan 20",
  );
});

it("starts each day with what the day before left", () => {
  const days = daysOf(example());
  expect(days[0]).toMatchObject({ start: "3200", end: "3200", movements: [] });
  expect(days[3]).toMatchObject({ start: "1000", end: "-400" });
  expect(days[3].movements.map(({ id }) => id)).toEqual(["2"]);
});

it("draws a flat step for each day, and zero between them", () => {
  const { line, area, zero } = drawSteps(["100", "-100"]);
  const [, first, second] = /^M0 ([\d.]+)H500V([\d.]+)H1000$/.exec(line)!;
  expect(Number(first)).toBeLessThan(zero);
  expect(Number(second)).toBeGreaterThan(zero);
  expect(area).toBe(`${line}V${zero}H0Z`);
  // Zero is always there, and an account that holds nothing can be drawn.
  expect(drawSteps(["50", "100"]).zero).toBeLessThanOrEqual(HEIGHT);
  expect(drawSteps(["0", "0"]).line).not.toContain("NaN");
});

it("names what moves and why", () => {
  const [rent, card] = example().movements;
  expect(movementName(rent, accounts)).toBe("Rent");
  expect(movementName(card, accounts)).toBe("To My credit_card");
  expect(movementName({ ...card, amount: "1400" }, accounts)).toBe(
    "From My credit_card",
  );
  expect(movementName({ ...card, other_account_id: null }, accounts)).toBe(
    "Planned payment",
  );
  expect(movementNote({ ...rent, about: true })).toBe(
    "Recurring payment, about",
  );
  expect(movementNote({ ...rent, late: true, due_on: "2025-12-29" })).toBe(
    "Recurring payment, was due Dec 29",
  );
});

it("says why nothing is shown, and what is left out", () => {
  expect(
    withheldText(
      example({ withheld: "old_balance", balance_on: "2025-12-01" }),
    ),
  ).toContain("Dec 1");
  expect(withheldText(example({ withheld: "currency" }))).toContain("dollars");
  expect(withheldText(example({ withheld: "unknown_balance" }))).toContain(
    "not known",
  );
  expect(leftOut(example())).toEqual([]);
  expect(
    leftOut(
      example({
        unconfirmed_pay: ["Side job"],
        late_pay: [
          { id: "3", name: "Payroll", late_on: "2025-12-29", amount: "3500" },
        ],
        incomplete: true,
      }),
    ),
  ).toEqual([
    "Payroll, $3,500.00, was due Dec 29. It counts once it arrives.",
    "Side job is not confirmed. Confirm it under “Expected income” to count it.",
    expect.stringContaining("may not be here yet"),
  ]);
});

it("offers only accounts that money can leave or reach", () => {
  expect(canPayFrom(accounts[0])).toBe(true);
  expect(canPayFrom(accounts[1])).toBe(false);
  expect(canPayTo(accounts[1])).toBe(true);
  for (const closed of [{ archived_at: "2025-01-01" }, { currency: "EUR" }])
    expect(canPayTo(account("savings", closed))).toBe(false);
  expect(holdsCash(account("savings"))).toBe(true);
  expect(holdsCash(account("investment"))).toBe(false);
});

it("checks a plan before it is sent", () => {
  const draft = {
    from: "checking",
    to: "credit_card",
    amount: "$1,400",
    dueOn: "2026-01-03",
  };
  const read = (changes: object) =>
    readPlan({ ...draft, ...changes }, "2025-12-31");
  expect(read({}).plan).toEqual({
    from_account_id: "checking",
    to_account_id: "credit_card",
    amount: "1400",
    due_on: "2026-01-03",
  });
  expect(read({ to: "" }).plan?.to_account_id).toBeNull();
  expect(read({ to: "checking" }).problems.to).toBeTruthy();
  expect(read({ amount: "lots" }).problems.amount).toBeTruthy();
  expect(read({ dueOn: "" }).problems.dueOn).toBeTruthy();
  expect(read({ dueOn: "2025-12-30" })).toMatchObject({
    plan: null,
    problems: { dueOn: "Choose a day from today on." },
  });
});

const plan = (changes: Partial<Planned>): Planned => ({
  id: "p",
  from_account_id: "checking",
  to_account_id: null,
  amount: "50",
  due_on: "2026-01-03",
  made_on: "2025-12-30",
  state: "upcoming",
  moved: false,
  ...changes,
});

it("asks again for an account that can't be used any more", () => {
  const start = (changes: Partial<Planned>) =>
    editPlan(plan(changes), accounts);
  expect(start({ to_account_id: "credit_card" })).toMatchObject({
    from: "checking",
    to: "credit_card",
  });
  expect(start({}).to).toBe("");
  const gone = start({ from_account_id: "old", to_account_id: "older" });
  expect(gone).toMatchObject({ from: GONE, to: GONE });
  expect(readPlan(gone, "2025-12-31")).toMatchObject({
    plan: null,
    problems: { from: "Choose an account.", to: "Choose where it goes." },
  });
});

it("says why a plan does not count any more", () => {
  expect(missedText(plan({}), "2026-01-09")).toBe(
    "was planned for Jan 3 and has not arrived.",
  );
  expect(missedText(plan({}), "2026-01-02")).toBe(
    "is planned for Jan 3, but the account it leaves is closed.",
  );
});

it("finds plans that no day shows, and those that did not happen", () => {
  const list = {
    today: "2025-12-31",
    as_of: "2025-12-31T12:00:00Z",
    currency: "USD",
    until: "2026-01-30",
    accounts: [
      example({ movements: [movement({ id: "p", kind: "planned" })] }),
      example({ withheld: "old_balance", movements: [] }),
    ],
    planned: [
      plan({}),
      plan({ id: "old", from_account_id: "savings" }),
      plan({ id: "far", due_on: "2026-03-01" }),
      plan({ id: "gone", due_on: "2025-12-01", state: "missed" }),
    ],
  } as CashAhead;
  expect(unseen(list).map(({ id }) => id)).toEqual(["old", "far"]);
  expect(missed(list).map(({ id }) => id)).toEqual(["gone"]);
  expect(planName(list.planned[0], accounts)).toBe("Payment from My checking");
  expect(planName(plan({ to_account_id: "credit_card" }), accounts)).toBe(
    "My checking to My credit_card",
  );
});
