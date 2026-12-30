import type { components } from "@finance/api-client";
import { dayLabel } from "../cash-flow-view/model";
import { nameOf, type Accounts } from "../cash-ahead/model";
import { exactMoney, money } from "../overview/format";
import type { Result } from "../planning/use-changes";

type Schema = components["schemas"];
export type MonthlyPlan = Schema["MonthlyPlan"];
export type PlanChoice = Schema["PlanChoice"];
type LedgerRow = Schema["LedgerRow"];
type Expected = Schema["ExpectedThisMonth"];

export type PlanResult = Result<MonthlyPlan>;
export interface MonthlyPlanSource {
  /** "none" when the server is too old to know it. */
  load: () => Promise<MonthlyPlan | "none" | null>;
  turnOn: (choice: PlanChoice) => Promise<PlanResult>;
  turnOff: () => Promise<PlanResult>;
}

const monthOf = new Intl.DateTimeFormat("en-US", {
  month: "long",
  timeZone: "UTC",
});
export const monthName = (day: string) =>
  monthOf.format(new Date(`${day}T00:00:00Z`));

/** Names in one sentence. Long lists end with how many more there are. */
export function listed(names: string[], most = 4) {
  const known = names.map((name) => name || "Unknown");
  const shown =
    known.length > most
      ? [...known.slice(0, most - 1), `${known.length - most + 1} more`]
      : known;
  if (shown.length < 2) return shown.join("");
  return `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}`;
}

/** An amount that is taken off. One below zero is added instead. */
export function less(amount: string) {
  if (Number(amount) === 0) return money("0");
  return amount.startsWith("-")
    ? `+${money(amount.slice(1))}`
    : money(`-${amount}`);
}

/** The figure that matters, or null while there is none. */
export function result({ remaining }: MonthlyPlan) {
  if (remaining === null) return null;
  return remaining.startsWith("-") && Number(remaining) < 0
    ? { over: true, amount: remaining.slice(1) }
    : { over: false, amount: remaining };
}

export interface Evidence {
  key: string;
  name: string;
  note: string;
  amount: string;
}
export interface PlanLine {
  key: string;
  name: string;
  amount: string;
  /** Each group adds up to a part of the amount. */
  groups: { title?: string; sum?: string; rows: Evidence[] }[];
}

const posted = (rows: LedgerRow[], amount: (row: LedgerRow) => string) =>
  rows.map((row) => ({
    key: row.id,
    name: row.merchant || "Unknown",
    note: dayLabel(row.posted_on),
    amount: amount(row),
  }));
const due = (rows: Expected[], amount: (value: string) => string) =>
  rows.map((row) => ({
    key: `${row.id}-${row.due_on}`,
    name: row.name || "Unknown",
    note: [
      row.late ? `Was due ${dayLabel(row.due_on)}` : dayLabel(row.due_on),
      ...(row.about ? ["about"] : []),
    ].join(", "),
    amount: amount(row.amount),
  }));

/** What the result is made of, each with its evidence. */
export function linesOf(plan: MonthlyPlan): PlanLine[] {
  const { income, spent, bills_due, savings } = plan;
  return [
    {
      key: "income",
      name: "Planned income",
      amount: money(income.amount),
      groups: [
        {
          title: "Posted",
          sum: money(income.posted),
          rows: posted(income.transactions, (row) => exactMoney(row.amount)),
        },
        {
          title: "Still expected",
          sum: money(income.expected),
          rows: due(income.paydays, money),
        },
      ],
    },
    {
      key: "spent",
      name: "Spent so far",
      amount: less(spent.amount),
      groups: [
        {
          rows: posted(spent.transactions, ({ amount }) =>
            amount.startsWith("-")
              ? exactMoney(amount)
              : `+${exactMoney(amount)}`,
          ),
        },
      ],
    },
    {
      key: "bills",
      name: "Bills still due",
      amount: less(bills_due.amount),
      groups: [{ rows: due(bills_due.bills, less) }],
    },
    {
      key: "savings",
      name: "Savings reserved",
      amount: less(savings.amount),
      groups: [
        {
          rows: savings.goals.map((goal) => ({
            key: goal.id,
            name: goal.name,
            note:
              Number(goal.added) === 0
                ? "Not added yet"
                : `${money(goal.added)} added`,
            amount: less(goal.amount),
          })),
        },
      ],
    },
  ];
}

/** Why there is no amount, and what helps. */
export function whyMissing(plan: MonthlyPlan) {
  const { missing, stopped_pay, silent_banks } = plan;
  return [
    ...(missing.includes("payday")
      ? ["No payday is confirmed. Confirm one under “Expected income”."]
      : []),
    ...(missing.includes("pay_stopped")
      ? [
          `${listed(stopped_pay)} did not arrive the last times. Change, pause or remove it under “Expected income”.`,
        ]
      : []),
    ...(missing.includes("bank_news")
      ? silent_banks.map(({ name, heard_on }) =>
          heard_on
            ? `${name || "A bank"} has sent nothing since ${dayLabel(heard_on)}.`
            : `${name || "A bank"} has not sent anything yet.`,
        )
      : []),
  ];
}

/** Accounts that fall below zero, whatever the plan says. */
export function shortfalls({ shortfalls }: MonthlyPlan, accounts: Accounts) {
  return shortfalls.map((shortfall) => {
    const { account_id, below_zero_on, recovers_on, below_again_on } =
      shortfall;
    const name = accounts ? nameOf(accounts, account_id) : "A cash account";
    const back = recovers_on
      ? `, until ${dayLabel(recovers_on)}${below_again_on ? `, and again on ${dayLabel(below_again_on)}` : ""}`
      : " and stays there for the next 30 days";
    return `${name} is expected to fall below zero on ${dayLabel(below_zero_on)}${back}.`;
  });
}

const total = (rows: { amount: string }[]) =>
  // Whole cents, so that nothing is lost on the way.
  rows.reduce((sum, { amount }) => sum + Math.round(Number(amount) * 100), 0) /
  100;

/** The days of each payday or bill together. */
function byId<Day extends { id: string }>(days: Day[]) {
  const found = new Map<string, Day[]>();
  for (const day of days)
    found.set(day.id, [...(found.get(day.id) ?? []), day]);
  return [...found.values()];
}

/** One line for each bill, with all of its days. */
function missedBills(missed: MonthlyPlan["missed_bills"]) {
  return byId(missed).map((days) => {
    const [{ name, closed }] = days;
    const why = closed ? "is in a closed account" : "did not come as expected";
    const dates = listed(days.map(({ due_on }) => dayLabel(due_on)));
    return `${name || "A bill"} ${why}, so ${money(`${total(days)}`)} for ${dates} is not taken off.`;
  });
}

/** What does not count, or not yet. */
export function leftOut(plan: MonthlyPlan) {
  const { late_pay, paused_pay, missed_bills, unconfirmed_pay } = plan;
  const { pending, planned, to_review, cards_to_review, covers } = plan;
  const many = (count: number, one: string, more: string) =>
    count === 1 ? `1 ${one}` : `${count} ${more}`;
  return [
    ...byId(late_pay).map(
      (days) =>
        `${days[0].name || "Pay"}, ${money(`${total(days)}`)}, was due ${listed(days.map(({ late_on }) => dayLabel(late_on)))}. It counts once it arrives.`,
    ),
    ...(paused_pay.length
      ? [
          `${listed(paused_pay)} ${paused_pay.length === 1 ? "is" : "are"} paused, so no pay is expected from there.`,
        ]
      : []),
    ...missedBills(missed_bills),
    ...(unconfirmed_pay.length
      ? [
          `${listed(unconfirmed_pay)} ${unconfirmed_pay.length === 1 ? "seems" : "seem"} to pay regularly. Confirm it under “Expected income” to count it.`,
        ]
      : []),
    ...(pending.length
      ? [
          `${many(pending.length, "pending charge", "pending charges")}, ${money(`${-total(pending)}`)}, ${pending.length === 1 ? "counts" : "count"} as spent once posted.`,
        ]
      : []),
    ...planned.map(
      ({ due_on, amount }) =>
        `Your planned payment of ${money(amount)} for ${dayLabel(due_on)} counts as spent once posted.`,
    ),
    ...(covers.idle_goals.length
      ? [`Nothing is reserved this month for ${listed(covers.idle_goals)}.`]
      : []),
    ...(to_review
      ? [
          `${many(to_review, "transaction needs", "transactions need")} review before ${to_review === 1 ? "it counts" : "they count"}.`,
        ]
      : []),
    ...(cards_to_review
      ? [
          `${many(cards_to_review, "card is", "cards are")} paid from here, but the purchases are missing.`,
        ]
      : []),
    ...(plan.other_currency
      ? [
          `${many(plan.other_currency, "transaction is", "transactions are")} not in dollars.`,
        ]
      : []),
    ...(plan.incomplete
      ? [
          "A bank sent transactions that could not be read, so some are missing.",
        ]
      : []),
  ];
}
