import type { components } from "@finance/api-client";
import { localToday, readAmount } from "../bills/draft";
import { dayLabel } from "../cash-flow-view/model";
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
export type Accounts = readonly Schema["DemoAccount"][] | null;
export const holdsCash = ({ kind, archived_at }: Account) =>
  CASH.has(kind) && !archived_at;
const usable = ({ currency, archived_at }: Account) =>
  currency === "USD" && !archived_at;
/** Money can leave what is owned, and not what is owed. */
export const canPayFrom = (account: Account) =>
  usable(account) && !DEBTS.has(account.kind);
export const canPayTo = usable;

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
export function movementNote({ kind, late, due_on, about }: Movement) {
  const what = {
    pending: "Pending",
    bill: "Recurring payment",
    pay: "Payday",
    planned: "Planned",
  }[kind];
  if (late) return `${what}, was due ${dayLabel(due_on)}`;
  return about ? `${what}, about` : what;
}

export const isNegative = (amount: string) =>
  amount.startsWith("-") && Number(amount) < 0;

/** The figure that matters most, and what it is. */
export function headline(account: AccountAhead) {
  const { lowest, below_zero_on, recovers_on, today } = account;
  if (!lowest || today === null) return null;
  const first = account.days[0].day;
  const label =
    lowest.day === first ? "Lowest today" : `Lowest on ${dayLabel(lowest.day)}`;
  if (!below_zero_on) return { label, amount: lowest.balance, note: null };
  const since =
    below_zero_on === first
      ? "Below zero today"
      : `Below zero from ${dayLabel(below_zero_on)}`;
  const amount = lowest.balance;
  if (!recovers_on)
    return { label, amount, note: `${since}, for the rest of the 30 days` };
  const again = account.days.find(
    ({ day, balance }) => day > recovers_on && isNegative(balance),
  );
  const back = `back on ${dayLabel(recovers_on)}`;
  return {
    label,
    amount,
    note: again
      ? `${since}, ${back}, and below zero again from ${dayLabel(again.day)}`
      : `${since}, and ${back}`,
  };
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

/** Every day with what it starts and ends with. */
export function daysOf({ days, today, movements }: AccountAhead): DayAhead[] {
  return days.map(({ day, balance }, i) => ({
    day,
    start: i ? days[i - 1].balance : (today ?? balance),
    end: balance,
    movements: movements.filter((movement) => movement.day === day),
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
        `${name || "Regular pay"} is not confirmed. Confirm it under “Expected income” to count it.`,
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
