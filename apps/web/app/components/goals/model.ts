import type { components } from "@finance/api-client";
import { localToday, readAmount } from "../bills/draft";
import { dayLabel } from "../cash-flow-view/model";
import { money } from "../overview/format";
import type { Result } from "../planning/use-changes";

type Schema = components["schemas"];
export type Goals = Schema["SavingsGoals"];
export type Goal = Schema["SavingsGoalItem"];
export type GoalChoice = Omit<Schema["GoalChoice"], "is_new">;
export type Progress = Schema["ProgressItem"];
export type ProgressChoice = Schema["ProgressChoice"];

export type GoalsResult = Result<Goals>;
export interface GoalSource {
  /** "none" when the server is too old to know them. */
  load: () => Promise<Goals | "none" | null>;
  /** One that is not new has to be there still. */
  save: (input: {
    id: string;
    goal: GoalChoice;
    isNew?: boolean;
  }) => Promise<GoalsResult>;
  remove: (id: string) => Promise<GoalsResult>;
  saveProgress: (input: {
    goal: string;
    id: string;
    progress: ProgressChoice;
  }) => Promise<GoalsResult>;
  removeProgress: (input: { goal: string; id: string }) => Promise<GoalsResult>;
}

const zero = (amount: string) => Number(amount) === 0;
const monthYear = new Intl.DateTimeFormat("en-US", {
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});
export const monthName = (day: string) =>
  monthYear.format(new Date(`${day}T00:00:00Z`));
const firstOf = (day: string) => day.slice(0, 8) + "01";
export function monthAfter(day: string, months = 1) {
  const [year, month] = day.split("-").map(Number);
  const next = new Date(Date.UTC(year, month - 1 + months, 1));
  return next.toISOString().slice(0, 10);
}

/** What stands under the name. */
export function stateText(goal: Goal) {
  const sum = `${money(goal.saved)} of ${money(goal.target)}`;
  if (goal.state === "reached") return `${sum}, reached`;
  if (goal.state === "paused") return `${sum}, paused`;
  if (goal.state === "overdue") return `${sum}, needs a new date`;
  return goal.due_on ? `${sum}, by ${monthName(goal.due_on)}` : sum;
}

/** What it needs each month, or nothing that anyone can say. */
export function monthlyText(goal: Goal, month: string) {
  const { state, monthly, suggested, this_month } = goal;
  if (state === "reached" || state === "paused") return null;
  if (monthly) {
    // The last one is only what was missing when the month began. What is added before
    // the first month is no part of one.
    const added = goal.starts_on > month ? 0 : Number(this_month.added);
    const most = Number(goal.missing) + added;
    return most < Number(monthly) ? most.toFixed(2) : monthly;
  }
  // The last month has no next one, but it can still miss something.
  return suggested ?? (zero(this_month.left) ? null : this_month.amount);
}

/** How the date and the progress lead to the suggestion. */
export function explain(goal: Goal, month: string): string[] {
  const { state, missing, months, suggested, last_amount, monthly } = goal;
  const lines: string[] = [];
  if (state === "reached")
    return ["You have what you wanted. Nothing more is set aside."];
  if (state === "overdue")
    lines.push(
      `${dayLabel(goal.due_on ?? "")} has passed and ${money(missing)} is still missing. Choose a new date.`,
    );
  else if (months && suggested) {
    const more = zero(goal.this_month.added) ? "" : "more ";
    const same = !last_amount || Number(last_amount) === Number(suggested);
    // What is still to go this month would lower it.
    const rest =
      more && !zero(goal.this_month.left)
        ? " if you add nothing else this month"
        : "";
    lines.push(
      `${money(missing)} is missing and ${months} ${more}${months === 1 ? "month counts" : "months count"}, until ${monthName(goal.due_on ?? "")}. That is ${money(suggested)} a month${same ? "" : `, and ${money(last_amount)} in the last one`}${rest}.`,
    );
  } else if (months === 0)
    lines.push(`${money(missing)} is missing. No other month is left.`);
  else
    lines.push(
      `${money(missing)} is missing. ${monthly ? "" : "Add a date or your own monthly amount to set something aside."}`.trim(),
    );
  if (monthly && state !== "paused")
    lines.push(`You set ${money(monthly)} a month yourself.`);
  if (state === "paused")
    lines.push("Nothing is set aside while it is paused.");
  else if (goal.starts_on > month)
    lines.push(`It starts in ${monthName(goal.starts_on)}.`);
  return lines;
}

/** How this month's part is doing. Null if there is none. */
export function thisMonth({ this_month: { amount, added, left } }: Goal) {
  if (zero(amount)) return null;
  if (zero(added)) return `${money(amount)} to set aside this month.`;
  return zero(left)
    ? `${money(added)} added this month.`
    : `${money(added)} added this month, ${money(left)} to go.`;
}

/** Between 0 and 100, and never full before it is. */
export function share({ saved, target }: Goal) {
  const part = Math.floor((Number(saved) / Number(target)) * 100);
  return Math.max(0, Math.min(100, part));
}

export interface GoalDraft {
  name: string;
  target: string;
  start: string;
  startsOn: string;
  dueOn: string;
  monthly: string;
}
const typed = (amount: string) => money(amount).replace(/[$,]/g, "");
/** From the 16th on, the next month is the first one. */
export function newGoal(today = localToday()): GoalDraft {
  const month = firstOf(today);
  return {
    name: "",
    target: "",
    start: "",
    startsOn: Number(today.slice(8)) > 15 ? monthAfter(month) : month,
    dueOn: "",
    monthly: "",
  };
}
export const editGoal = (goal: Goal): GoalDraft => ({
  name: goal.name,
  target: typed(goal.target),
  start: typed(goal.start_amount),
  startsOn: goal.starts_on,
  dueOn: goal.due_on ?? "",
  monthly: goal.monthly ? typed(goal.monthly) : "",
});
export const storedGoal = (goal: Goal): GoalChoice => ({
  name: goal.name,
  target: goal.target,
  start_amount: goal.start_amount,
  starts_on: goal.starts_on,
  due_on: goal.due_on,
  monthly: goal.monthly,
  paused: goal.paused,
});

/** This month and the next ones, and the stored one if it is earlier. */
export function startMonths(chosen: string, today = localToday()) {
  const month = firstOf(today);
  const months = Array.from({ length: 12 }, (_, i) => monthAfter(month, i));
  return months.includes(chosen) ? months : [chosen, ...months].sort();
}

const isZero = (typed: string) => /^\s*\$?\s*0*(\.0{0,2})?\s*$/.test(typed);
/** What is wrong with each field, or what is saved. */
export function readGoal(
  draft: GoalDraft,
  { paused = false, due }: { paused?: boolean; due?: string | null } = {},
  today = localToday(),
) {
  const name = draft.name.trim().replace(/\s+/g, " ");
  const target = readAmount(draft.target);
  const start = isZero(draft.start) ? "0" : readAmount(draft.start);
  const monthly = draft.monthly.trim() ? readAmount(draft.monthly) : null;
  const problems = {
    name: name ? undefined : "Enter a name, such as Emergency fund.",
    target: target ? undefined : "Enter an amount, such as 6000.",
    start: start ? undefined : "Enter an amount, or 0.",
    dueOn:
      !draft.dueOn || draft.dueOn === due
        ? undefined
        : draft.dueOn < today
          ? "Choose a day from today on."
          : draft.dueOn < draft.startsOn
            ? "This is before the first month."
            : undefined,
    monthly:
      draft.monthly.trim() && !monthly
        ? "Enter an amount, or leave it empty."
        : undefined,
  };
  const goal: GoalChoice | null =
    target && start && !Object.values(problems).some(Boolean)
      ? {
          name,
          target,
          start_amount: start,
          starts_on: draft.startsOn,
          due_on: draft.dueOn || null,
          monthly,
          paused,
        }
      : null;
  return { problems, goal };
}

export interface ProgressDraft {
  out: boolean;
  amount: string;
  madeOn: string;
}
export function readProgress(
  draft: ProgressDraft,
  saved: string,
  today = localToday(),
) {
  const amount = readAmount(draft.amount);
  const problems = {
    amount: !amount
      ? "Enter an amount, such as 250."
      : draft.out && Number(amount) > Number(saved)
        ? `There is only ${money(saved)} in it.`
        : undefined,
    madeOn: !draft.madeOn
      ? "Enter a whole date."
      : draft.madeOn > today
        ? "Choose a day up to today."
        : // Such as the year 26.
          Number(draft.madeOn.slice(0, 4)) < Number(today.slice(0, 4)) - 49
          ? "Choose a day within 50 years."
          : undefined,
  };
  const progress: ProgressChoice | null =
    amount && !problems.amount && !problems.madeOn
      ? { amount: draft.out ? `-${amount}` : amount, made_on: draft.madeOn }
      : null;
  return { problems, progress };
}
