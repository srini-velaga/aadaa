import { expect, it } from "vitest";
import {
  belowZero,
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
  movingDays,
  movementNote,
  planName,
  stillDue,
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

it("leads with the lowest day", () => {
  expect(headline(example())).toEqual({
    label: "Lowest projected balance · Jan 3",
    amount: "-400",
  });
  expect(
    headline(example({ lowest: { day: "2025-12-31", balance: "-5" } }))?.label,
  ).toBe("Lowest projected balance · today");
  expect(headline(example({ lowest: null }))).toBeNull();
});

it("warns how far below zero an account falls, and until when", () => {
  expect(belowZero(example(), "Checking")).toEqual({
    falls: "Checking may fall $400.00 below zero on Jan 3.",
    then: "Its projected balance returns above zero on Jan 5.",
  });
  expect(belowZero(example({ recovers_on: null }), "Checking")?.then).toBe(
    "It stays below zero for the rest of the 30 days.",
  );
  expect(
    belowZero(example({ below_zero_on: "2025-12-31" }), "Checking")?.falls,
  ).toBe("Checking may be below zero today, and $400.00 below on Jan 3.");
  const [...days] = example().days;
  days.push({ day: "2026-01-06", balance: "-1" });
  expect(belowZero(example({ days }), "Checking")?.then).toBe(
    "Its projected balance returns above zero on Jan 5, and falls below again on Jan 6.",
  );
  expect(belowZero(example({ below_zero_on: null }), "Checking")).toBeNull();
});

it("keeps the days that move without a balance", () => {
  const [first] = movingDays(example());
  expect(first).toMatchObject({
    day: "2026-01-01",
    start: "3200",
    end: "1000",
  });
  const withheld = movingDays(
    example({ withheld: "old_balance", days: [], today: null }),
  );
  expect(withheld.map(({ day }) => day)).toEqual([
    "2026-01-01",
    "2026-01-03",
    "2026-01-05",
  ]);
  expect(withheld[0].end).toBeUndefined();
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
  expect(movementNote({ ...rent, late: true, due_on: "2025-12-29" })).toBe(
    "Scheduled bill, was due Dec 29",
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
    "Side job is not confirmed, so it does not count.",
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

it("leaves out a bill that its account does not list any more", () => {
  const due = { id: "bill", due_on: "2027-01-20", amount: "5" };
  const bill = (from?: string) =>
    ({
      id: "bill",
      transactions: from ? [{ account_id: from }] : [],
    }) as unknown as Parameters<typeof stillDue>[1];
  const list = (
    movements: string[],
    withheld: string | null = null,
    day = due.due_on,
  ) =>
    ({
      accounts: [
        {
          account_id: "a",
          withheld,
          movements: movements.map((id) => ({ id, due_on: day })),
        },
      ],
    }) as unknown as CashAhead;
  const accounts = [
    { id: "a", kind: "checking" },
    { id: "old", kind: "checking", continued_by: "a" },
    { id: "closed", kind: "checking" },
    { id: "card", kind: "credit_card" },
  ] as unknown as Accounts;
  expect(stillDue(due, bill("a"), list(["bill"]), accounts)).toBe(true);
  expect(stillDue(due, bill("a"), list(["other"]), accounts)).toBe(false);
  // The next one is no reason to show the one that is being paid.
  const next = list(["bill"], null, "2027-02-20");
  expect(stillDue(due, bill("a"), next, accounts)).toBe(false);
  // An older API does not say what moves without a balance.
  expect(stillDue(due, bill("a"), list([], "old_balance"), accounts)).toBe(
    true,
  );
  const from = (withheld: string) =>
    stillDue(due, bill("a"), list([], withheld), accounts, {
      upcoming_from: "2027-01-10",
    });
  expect(from("old_balance")).toBe(false);
  expect(from("currency")).toBe(true);
  expect(stillDue(due, bill("card"), list([]), accounts)).toBe(true);
  // A typed-in account that goes on as one of a bank.
  expect(stillDue(due, bill("old"), list([]), accounts)).toBe(false);
  expect(stillDue(due, bill("old"), list(["bill"]), accounts)).toBe(true);
  // One that ended, with a bill that its owner still expects.
  expect(stillDue(due, bill("closed"), list([]), accounts)).toBe(true);
  expect(stillDue(due, bill(), list([]), accounts)).toBe(true);
  expect(stillDue(due, bill("card"), list([]), null)).toBe(true);
});
