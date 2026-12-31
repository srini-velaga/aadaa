import type { components } from "@finance/api-client";
import { localToday, readAmount } from "../bills/draft";
import { dayLabel, magnitude } from "../cash-flow-view/model";
import { toPlotNumber } from "../charts/charts-format";
import { scaleOf } from "../hills/hills";
import { money } from "../overview/format";
import type { Result } from "../planning/use-changes";

type Schema = components["schemas"];
export type CashAhead = Schema["CashProjections"];
export type AccountAhead = Schema["AccountProjection"];
export type Movement = Schema["ExpectedMovement"];
export type Planned = Schema["PlannedItem"];
export type PlannedChoice = Schema["PlannedChoice"];

export type CashAheadResult = Result<CashAhead>;
export interface CashAheadSource {
  /** "none" when the server is too old to know them. */
  load: () => Promise<CashAhead | "none" | null>;
  save: (input: {
    id: string;
    plan: PlannedChoice;
  }) => Promise<CashAheadResult>;
  remove: (id: string) => Promise<CashAheadResult>;
}

const CASH = new Set(["checking", "savings", "cash"]);
const DEBTS = new Set(["credit_card", "loan", "mortgage", "other_debt"]);
type Account = Pick<Schema["DemoAccount"], "kind" | "archived_at" | "currency">;
export type Accounts =
  | readonly (Schema["DemoAccount"] &
      Partial<Pick<Schema["Account"], "continued_by">>)[]
  | null;
export const holdsCash = ({ kind, archived_at }: Account) =>
  CASH.has(kind) && !archived_at;
const usable = ({ currency, archived_at }: Account) =>
  currency === "USD" && !archived_at;
/** Money can leave what is owned, and not what is owed. */
export const canPayFrom = (account: Account) =>
  usable(account) && !DEBTS.has(account.kind);
export const canPayTo = usable;

/** One day that a bill is due. All that are late move on the same day. */
export const sameDue = ({ id, due_on }: { id: string; due_on: string }) =>
  id + due_on;
/**
 * Whether the server said what moves in it. An older API, which also leaves out the day
 * of the bills, does not without a recent balance. Nor does any in another currency.
 */
export const listsMoves = (
  { withheld, movements }: Pick<AccountAhead, "withheld" | "movements">,
  bills: { upcoming_from?: string } | undefined,
) =>
  !withheld ||
  movements.length > 0 ||
  (withheld !== "currency" && !!bills?.upcoming_from);
/**
 * Whether a bill is still to be paid from where it was paid last. An account that lists
 * its movements leaves out what is already being paid. No list has those of a card.
 */
export function stillDue(
  due: Schema["ExpectedPayment"],
  { transactions }: Schema["RecurringItem"],
  { accounts: listed }: CashAhead,
  accounts: Accounts,
  bills?: { upcoming_from?: string },
) {
  const same = (each: Movement) => sameDue(each) === sameDue(due);
  if (listed.some(({ movements }) => movements.some(same))) return true;
  const from = transactions[0]?.account_id;
  // A closed one can go on as another, which then lists the bill. Without that one, no
  // account does, and the bill can still be due.
  const next = accounts?.find(({ id }) => id === from)?.continued_by;
  const own = listed.find(({ account_id }) => account_id === (next ?? from));
  return !own || !listsMoves(own, bills);
}

export const nameOf = (accounts: Accounts, id: string | null) =>
  accounts?.find((account) => account.id === id)?.name ?? "another account";

/** What moves, in a few words. */
export function movementName(
  { kind, name, amount, other_account_id }: Movement,
  accounts: Accounts,
) {
  if (kind !== "planned") return name || "Unknown";
  if (!other_account_id) return "Planned payment";
  return amount.startsWith("-")
    ? `To ${nameOf(accounts, other_account_id)}`
    : `From ${nameOf(accounts, other_account_id)}`;
}

/** Why it is there, and what is special about it. */
export function movementNote({ kind, late, due_on }: Movement) {
  const what = {
    pending: "Pending",
    bill: "Scheduled bill",
    pay: "Expected income",
    planned: "Planned",
  }[kind];
  return late ? `${what}, was due ${dayLabel(due_on)}` : what;
}

export const isNegative = (amount: string) =>
  amount.startsWith("-") && Number(amount) < 0;

/** The figure that matters most, and what it is. */
export function headline({ lowest, today, days }: AccountAhead) {
  if (!lowest || today === null) return null;
  const day = lowest.day === days[0].day ? "today" : dayLabel(lowest.day);
  return { label: `Lowest projected balance · ${day}`, amount: lowest.balance };
}

/** That an account is expected to fall below zero, for how long and how far. */
export function belowZero(account: AccountAhead, name: string) {
  const { lowest, below_zero_on, recovers_on } = account;
  if (!lowest || !below_zero_on) return null;
  const today = below_zero_on === account.days[0].day;
  const day = today ? "today" : `on ${dayLabel(below_zero_on)}`;
  const far = money(magnitude(lowest.balance));
  const falls =
    lowest.day === below_zero_on
      ? `${name} may ${today ? "be" : "fall"} ${far} below zero ${day}.`
      : `${name} may ${today ? "be" : "fall"} below zero ${day}, and ${far} below on ${dayLabel(lowest.day)}.`;
  const again = account.days.find(
    ({ day, balance }) =>
      recovers_on && day > recovers_on && isNegative(balance),
  );
  const then = !recovers_on
    ? "It stays below zero for the rest of the 30 days."
    : `Its projected balance returns above zero on ${dayLabel(recovers_on)}${again ? `, and falls below again on ${dayLabel(again.day)}` : ""}.`;
  return { falls, then };
}

/** Why an account shows no figure, and what helps. */
export function withheldText({ withheld, balance_on }: AccountAhead) {
  switch (withheld) {
    case "old_balance":
      return `Its last balance is from ${dayLabel(balance_on ?? "")}, which is too old to look ahead from. Update it to see the next 30 days.`;
    case "currency":
      return "Only accounts in US dollars can be shown.";
    default:
      return "Its balance is not known. Add one to see the next 30 days.";
  }
}

export interface DayAhead {
  day: string;
  /** What there is before anything of that day. */
  start: string;
  end: string;
  movements: Movement[];
}
/** Without a recent balance, only what moves is known. */
export type Moving = Pick<DayAhead, "day" | "movements"> & Partial<DayAhead>;

/** Every day with what it starts and ends with. */
export function daysOf({ days, today, movements }: AccountAhead): DayAhead[] {
  return days.map(({ day, balance }, i) => ({
    day,
    start: i ? days[i - 1].balance : (today ?? balance),
    end: balance,
    movements: movements.filter((movement) => movement.day === day),
  }));
}

/** The days on which something moves. */
export function movingDays(account: AccountAhead): Moving[] {
  if (!account.withheld)
    return daysOf(account).filter(({ movements }) => movements.length);
  const days = [...new Set(account.movements.map(({ day }) => day))];
  return days.map((day) => ({
    day,
    movements: account.movements.filter((movement) => movement.day === day),
  }));
}

export const WIDTH = 1000;
export const HEIGHT = 200;
const EDGE = 8;

/**
 * One step for each day, because nobody knows when in the day the money moves. The last
 * value is where zero is.
 */
export function drawSteps(balances: readonly string[]) {
  const values = balances.map((balance) => toPlotNumber(balance) ?? 0);
  const scale = scaleOf([...values, 0], true)!;
  const y = (value: number) =>
    +(
      EDGE +
      ((scale.high - value) / (scale.high - scale.low)) * (HEIGHT - 2 * EDGE)
    ).toFixed(2);
  const width = WIDTH / values.length;
  const line = values
    .map((value, i) => {
      const from = +(i * width).toFixed(2);
      const to = +((i + 1) * width).toFixed(2);
      return `${i ? "V" + y(value) : `M${from} ${y(value)}`}H${to}`;
    })
    .join("");
  const zero = y(0);
  return { line, area: `${line}V${zero}H0Z`, zero };
}

/** Those on none of the days that are shown, such as later or from another account. */
export const unseen = ({ planned, accounts }: CashAhead) => {
  const shown = new Set(
    accounts.flatMap(({ movements }) => movements.map(({ id }) => id)),
  );
  return planned.filter(
    ({ id, state }) => state !== "missed" && !shown.has(id),
  );
};
export const missed = ({ planned }: CashAhead) =>
  planned.filter(({ state }) => state === "missed");

/** Why it is asked about. Before its day, only a closed account can be the reason. */
export const missedText = ({ due_on }: Planned, today = localToday()) =>
  due_on < today
    ? `was planned for ${dayLabel(due_on)} and has not arrived.`
    : `is planned for ${dayLabel(due_on)}, but the account it leaves is closed.`;

export function planName(
  { from_account_id, to_account_id }: Planned,
  accounts: Accounts,
) {
  const from = nameOf(accounts, from_account_id);
  return to_account_id
    ? `${from} to ${nameOf(accounts, to_account_id)}`
    : `Payment from ${from}`;
}

/** For an account that can't be used any more, so that nobody saves another one. */
export const GONE = "gone";

export interface PlanDraft {
  /** Can be GONE. */
  from: string;
  /** Empty for something that is not one of the owner's accounts, or GONE. */
  to: string;
  amount: string;
  dueOn: string;
}
const usableId = (
  id: string,
  accounts: NonNullable<Accounts>,
  can: (account: Account) => boolean,
) => (accounts.some((each) => each.id === id && can(each)) ? id : GONE);
export const editPlan = (
  plan: Planned,
  accounts: NonNullable<Accounts>,
): PlanDraft => ({
  from: usableId(plan.from_account_id, accounts, canPayFrom),
  to: plan.to_account_id
    ? usableId(plan.to_account_id, accounts, canPayTo)
    : "",
  amount: money(plan.amount).replace(/[$,]/g, ""),
  // A day that has passed can't be planned again.
  dueOn: plan.due_on < localToday() ? "" : plan.due_on,
});
export const stored = (plan: Planned): PlannedChoice => ({
  from_account_id: plan.from_account_id,
  to_account_id: plan.to_account_id,
  amount: plan.amount,
  due_on: plan.due_on,
  // What arrived since then is still the same one.
  made_on: plan.made_on,
});

/** What is wrong with each field, or what is saved. */
export function readPlan(draft: PlanDraft, today = localToday()) {
  const amount = readAmount(draft.amount);
  const problems = {
    from: draft.from === GONE ? "Choose an account." : undefined,
    to:
      draft.to === GONE
        ? "Choose where it goes."
        : draft.to === draft.from
          ? "Choose two different accounts."
          : undefined,
    amount: amount ? undefined : "Enter an amount, such as 250.",
    dueOn: !draft.dueOn
      ? "Enter a whole date."
      : draft.dueOn < today
        ? "Choose a day from today on."
        : undefined,
  };
  const plan: PlannedChoice | null =
    amount && !problems.from && !problems.to && !problems.dueOn
      ? {
          from_account_id: draft.from,
          to_account_id: draft.to || null,
          amount,
          due_on: draft.dueOn,
        }
      : null;
  return { problems, plan };
}

/** What the figures leave out, beyond everyday spending. */
export function leftOut(account: AccountAhead) {
  const { late_pay, unconfirmed_pay, pending_in, incomplete } = account;
  return [
    ...late_pay.map(
      ({ name, late_on, amount }) =>
        `${name || "Pay"}, ${money(amount)}, was due ${dayLabel(late_on)}. It counts once it arrives.`,
    ),
    ...unconfirmed_pay.map(
      (name) =>
        `${name || "Regular pay"} is not confirmed, so it does not count.`,
    ),
    ...pending_in.map(
      ({ merchant, amount }) =>
        `${merchant || "A deposit"}, ${money(amount)}, is still pending.`,
    ),
    ...(incomplete
      ? [
          "Some transactions may not be here yet, so a payment can be missing or count twice.",
        ]
      : []),
  ];
}
