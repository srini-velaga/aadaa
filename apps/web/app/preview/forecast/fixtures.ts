import type {
  AccountAhead,
  CashAhead,
  Movement,
  Planned,
} from "../../components/cash-ahead/model";
import { addAmounts } from "../../components/charts/charts-format";
import type { Ahead, Recurring } from "../../components/overview/payments";
import type { OverviewSource } from "../../components/overview/reports";
import type { Payday, Paydays } from "../../components/paydays/draft";

export const FIXTURES = [
  "limited",
  "suggested",
  "scheduled",
  "low",
  "accounts",
  "withheld",
  "busy",
  "late",
  "card",
  "savings",
  "demo",
  "outdated",
  "failing",
  "no-estimate",
  "no-bills",
  "long",
] as const;

const TODAY = "2026-12-31";
const as_of = TODAY + "T12:00:00Z";
const CHECKING = "checking";
const SAVINGS = "savings";
type Account = NonNullable<
  Awaited<ReturnType<OverviewSource["loadAccounts"]>>
>[number];
export const accounts: Account[] = [
  { id: CHECKING, name: "Checking", kind: "checking" as const },
  { id: SAVINGS, name: "Vacation savings", kind: "savings" as const },
].map((each) => ({
  ...each,
  currency: "USD",
  balance: null,
  archived_at: null,
  institution_name: null,
  source: "manual",
}));

const dayAfter = (day: string, days: number) =>
  new Date(Date.parse(day) + days * 86_400_000).toISOString().slice(0, 10);

const bills = [
  { id: "rent", name: "Rent", due_on: "2027-01-02", amount: "1250.00" },
  { id: "power", name: "Electricity", due_on: "2027-01-10", amount: "90.00" },
  { id: "net", name: "Internet", due_on: "2027-01-15", amount: "60.00" },
];
type Bill = (typeof bills)[number] & { account?: string };

function recurring(due: Bill[]): Recurring {
  const a_month = addAmounts(["0", ...due.map(({ amount }) => amount)]);
  return {
    as_of,
    currency: "USD",
    payments: due.map(({ id, name, due_on, amount, account }) => ({
      id,
      name,
      category: "utilities",
      amount,
      amount_before: null,
      rhythm: "monthly",
      varies: id === "power",
      expected: amount,
      last_on: dayAfter(due_on, -31),
      next_on: due_on,
      stopped: false,
      dropped: false,
      a_month: amount,
      a_year: addAmounts(Array(12).fill(amount)),
      transactions: [
        {
          id,
          account_id: account ?? CHECKING,
          posted_on: dayAfter(due_on, -31),
          merchant: name,
          amount: "-" + amount,
          currency: "USD",
        },
      ],
      schedule: null,
    })),
    a_month,
    a_year: addAmounts(Array(12).fill(a_month)),
    upcoming_from: TODAY,
    upcoming_until: "2027-02-01",
    upcoming: due.map(({ id, due_on, amount }) => ({ id, due_on, amount })),
  };
}

function ahead(name: string, list: Recurring): Ahead {
  const total = "2460.00";
  const part = list.a_month;
  const other = addAmounts([total, "-" + part]);
  return {
    as_of,
    currency: "USD",
    next_month: "2027-01",
    expected:
      name === "limited"
        ? null
        : {
            total,
            recurring: part,
            other,
            due: list.upcoming.map((due) => {
              const payment = list.payments.find(({ id }) => id === due.id)!;
              const { name, category, varies } = payment;
              return { ...due, name, category, varies };
            }),
            months: ["2026-11", "2026-10", "2026-09"].map((month, i) => ({
              month,
              amount: i === 1 ? other : addAmounts([other, i ? "50" : "-50"]),
              middle: i === 1,
              transactions: 1,
              categories: [
                {
                  category: "groceries",
                  amount:
                    i === 1 ? other : addAmounts([other, i ? "50" : "-50"]),
                },
              ],
            })),
          },
    needed_months: 3,
    full_months: name === "limited" ? 1 : 3,
    ready_in: name === "limited" ? "2027-03" : null,
    saved: null,
  };
}

const deposit = (posted_on: string) => ({
  id: "pay-" + posted_on,
  account_id: CHECKING,
  merchant: "Harbor Books",
  currency: "USD",
  amount: "2400.00",
  posted_on,
});
const deposits = [
  "2026-12-20",
  "2026-12-05",
  "2026-11-20",
  "2026-11-05",
  "2026-10-20",
  "2026-10-05",
].map(deposit);
const rhythm = {
  account_id: CHECKING,
  name: "Harbor Books",
  deposits,
  expected: "2400.00",
  month_days: [5, 20],
  rhythm: "twice_a_month" as const,
  varies: false,
  next_on: "2027-01-05",
};
const PAID = ["2027-01-05", "2027-01-20"];
const payday = (id: string, state: Payday["state"] = "expected") =>
  ({
    ...rhythm,
    id,
    amount: null,
    all_deposits: deposits.map(({ id }) => id),
    picked: deposits.map(({ id }) => id),
    not_deposits: [],
    due_on: "2027-01-05",
    following: "2027-01-20",
    late_on: null,
    paused_on: null,
    skipped: [],
    state,
  }) as unknown as Payday;

/** Every day until the end, with what is left. In cents, so that it is exact. */
function project(
  account_id: string,
  balance: string,
  movements: Movement[],
): AccountAhead {
  let cents = Math.round(Number(balance) * 100);
  const text = () => (cents / 100).toFixed(2);
  const days = Array.from({ length: 31 }, (_, i) => {
    const day = dayAfter(TODAY, i);
    for (const each of movements)
      if (each.day === day) cents += Math.round(Number(each.amount) * 100);
    return { day, balance: text() };
  });
  const lowest = days.reduce((low, each) =>
    Number(each.balance) < Number(low.balance) ? each : low,
  );
  const below = days.findIndex((each) => Number(each.balance) < 0);
  const back = days.findIndex(
    (each, i) => below >= 0 && i > below && Number(each.balance) >= 0,
  );
  return {
    account_id,
    withheld: null,
    balance_on: TODAY,
    balance,
    today: balance,
    since: [],
    days,
    movements,
    lowest,
    below_zero_on: days[below]?.day ?? null,
    recovers_on: days[back]?.day ?? null,
    pending_in: [],
    late_pay: [],
    unconfirmed_pay: [],
    incomplete: false,
  };
}

const movement = (
  kind: Movement["kind"],
  id: string,
  name: string | null,
  day: string,
  amount: string,
): Movement => ({
  kind,
  id,
  name,
  day,
  due_on: day,
  amount,
  about: id === "power",
  late: false,
  other_account_id: null,
});

export function start(name: string) {
  const long = "A very long synthetic company name " + "A".repeat(60);
  const due: Bill[] =
    name === "limited" || name === "suggested"
      ? []
      : name === "long"
        ? bills.map((bill) => ({ ...bill, name: long }))
        : name === "busy"
          ? bills.map((bill) => ({ ...bill, due_on: "2027-01-05" }))
          : name === "card"
            ? [
                ...bills.map((bill) =>
                  bill.id === "net" ? { ...bill, account: "card" } : bill,
                ),
                {
                  id: "water",
                  name: "Water",
                  due_on: "2027-01-12",
                  amount: "25.00",
                  account: SAVINGS,
                },
              ]
            : name === "savings"
              ? []
              : name === "demo"
                ? [
                    ...bills,
                    {
                      id: "gym",
                      name: "Gym",
                      due_on: "2027-01-31",
                      amount: "30.00",
                    },
                  ]
                : bills;
  const list = recurring(due);
  // The sample ends long before today.
  if (name === "demo") list.as_of = "2027-03-15T12:00:00Z";
  // The rent and the water are already being paid, so no account has them.
  const moving = due.filter(({ id }) => name !== "card" || id === "power");
  const pays = !["limited", "suggested", "savings"].includes(name);
  let paydays: Payday[] = pays
    ? [payday("salary", name === "late" ? "stopped" : "expected")]
    : [];
  let dismissed = name !== "suggested";
  let planned: Planned[] = [];
  let failing = name === "failing";
  const answer = (): Paydays => {
    const known = paydays.some(({ state }) => state === "expected");
    return {
      as_of,
      currency: "USD",
      next_month: {
        month: "2027-01-01",
        amount: known ? "4800.00" : "0",
        about: false,
        days: known ? PAID : [],
      },
      paydays,
      sources: ["limited", "suggested"].includes(name) ? [] : [deposits[0]],
      suggestions:
        dismissed || paydays.length
          ? []
          : [{ ...rhythm, not_deposits: [], other_rhythm: null }],
    };
  };
  const projections = (): CashAhead => {
    const from = (account: string) =>
      planned.flatMap((plan) =>
        plan.from_account_id === account
          ? [
              {
                ...movement(
                  "planned",
                  plan.id,
                  "",
                  plan.due_on,
                  "-" + plan.amount,
                ),
                other_account_id: plan.to_account_id,
              },
            ]
          : plan.to_account_id === account
            ? [
                {
                  ...movement("planned", plan.id, "", plan.due_on, plan.amount),
                  other_account_id: plan.from_account_id,
                },
              ]
            : [],
      );
    const moves = [
      ...moving.map((bill) =>
        movement("bill", bill.id, bill.name, bill.due_on, "-" + bill.amount),
      ),
      ...(answer().next_month.days.length
        ? PAID.map((day) =>
            movement("pay", "salary", "Harbor Books", day, "2400.00"),
          )
        : []),
      ...from(CHECKING),
    ].sort((a, b) => a.day.localeCompare(b.day));
    const balance = ["low", "accounts", "late"].includes(name)
      ? "1100.00"
      : "1850.00";
    const checking = project(CHECKING, balance, moves);
    if (name === "withheld")
      Object.assign(checking, {
        withheld: "old_balance",
        balance_on: "2026-10-02",
        today: null,
        days: [],
        lowest: null,
        below_zero_on: null,
        recovers_on: null,
      });
    return {
      as_of,
      currency: "USD",
      until: dayAfter(TODAY, 30),
      accounts: ["accounts", "savings", "card"].includes(name)
        ? [checking, project(SAVINGS, "300.00", from(SAVINGS))]
        : [checking],
      planned,
    } as CashAhead;
  };
  const once = async <T>(value: () => T) => (failing ? null : value());
  if (failing) setTimeout(() => (failing = false), 1500);
  const signedIn = name !== "demo";
  const old = name === "outdated";
  const source: Pick<
    OverviewSource,
    | "loadAhead"
    | "loadAheadMonth"
    | "loadRecurring"
    | "openPayment"
    | "cashAhead"
    | "paydays"
    | "goals"
    | "monthlyPlan"
  > = {
    loadAhead: () =>
      once(() => (name === "no-estimate" ? null : ahead(name, list))),
    loadRecurring: () => once(() => (name === "no-bills" ? null : list)),
    loadAheadMonth: async () => null,
  };
  if (signedIn)
    Object.assign(source, {
      openPayment: () => {},
      paydays: {
        load: async () => (old ? "none" : once(answer)),
        preview: async () => ({ ok: false, error: "Not in this preview." }),
        save: async ({ id }) => {
          paydays = [payday(id)];
          return { ok: true, list: answer() };
        },
        remove: async () => {
          paydays = [];
          return { ok: true, list: answer() };
        },
        dismiss: async (input) => {
          dismissed = input.dismissed;
          return { ok: true, list: answer() };
        },
      },
      cashAhead: {
        load: async () => (old ? "none" : once(projections)),
        save: async ({ id, plan }) => {
          planned = [
            ...planned.filter((each) => each.id !== id),
            {
              ...plan,
              id,
              made_on: TODAY,
              moved: false,
              state: "upcoming",
            } as Planned,
          ];
          return { ok: true, list: projections() };
        },
        remove: async (id) => {
          planned = planned.filter((each) => each.id !== id);
          return { ok: true, list: projections() };
        },
      },
      goals: {
        load: async () => ({
          as_of,
          currency: "USD",
          goals: [],
          month: "2026-12-01",
          reserved: "0",
        }),
        save: async () => ({ ok: false, error: "Not in this preview." }),
        remove: async () => ({ ok: false, error: "Not in this preview." }),
        removeProgress: async () => ({
          ok: false,
          error: "Not in this preview.",
        }),
        saveProgress: async () => ({
          ok: false,
          error: "Not in this preview.",
        }),
      },
      monthlyPlan: {
        load: async () => "none",
        turnOn: async () => ({ ok: false, error: "Not in this preview." }),
        turnOff: async () => ({ ok: false, error: "Not in this preview." }),
      },
    } satisfies Partial<OverviewSource>);
  return source;
}
