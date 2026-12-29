import type { components } from "@finance/api-client";
import { localToday, MAX_PICKED, readAmount } from "../bills/draft";
import type { PreviewAnswer } from "../bills/form-parts";
import { dayLabel } from "../cash-flow-view/model";

type Schema = components["schemas"];
export type Paydays = Schema["Paydays"];
export type Payday = Schema["PaydayItem"];
export type PaydaySuggestion = Schema["PaydaySuggestion"];
export type PaydayPreview = Schema["PaydayPreview"];
export type PaydayChoice = Schema["PaydayChoice"];
export type PayRhythm = Payday["rhythm"];

export const payRhythms: Record<PayRhythm, string> = {
  weekly: "Weekly",
  every_two_weeks: "Every two weeks",
  twice_a_month: "Twice a month",
  monthly: "Monthly",
};

/** What the owner chose so far. Null asks for a suggestion. */
export interface PaydayDraft {
  /** Of the payday that is being changed. Null for a new one. */
  id: string | null;
  deposits: readonly string[];
  notDeposits: readonly string[];
  rhythm: PayRhythm | null;
  /** Empty while no whole date is typed. */
  nextOn: string | null;
  monthDays: readonly number[] | null;
  varies: boolean | null;
  amount: string | null;
  /** Whether the owner chose the day, so that nothing else changes it. */
  dayChosen: boolean;
}

export type PaydayResult =
  { ok: true; list: Paydays } | { ok: false; error: string };
export interface PaydaySource {
  /** "none" when the server is too old to know paydays. */
  load: () => Promise<Paydays | "none" | null>;
  preview: (draft: PaydayDraft) => Promise<PreviewAnswer<PaydayPreview>>;
  save: (input: { id: string; payday: PaydayChoice }) => Promise<PaydayResult>;
  remove: (id: string) => Promise<PaydayResult>;
  dismiss: (input: {
    deposit: string;
    dismissed: boolean;
  }) => Promise<PaydayResult>;
}

const ids = (rows: readonly { id: string }[]) => rows.map(({ id }) => id);
const unique = (...lists: readonly string[][]) =>
  [...new Set(lists.flat())].slice(0, MAX_PICKED);

/** Also those that fit only until now, such as by a typed amount. Newest first. */
const allOf = (p: Payday) => unique(ids(p.deposits), p.picked, p.all_deposits);

export const newPayday = (deposit: string): PaydayDraft => ({
  id: null,
  deposits: [deposit],
  notDeposits: [],
  rhythm: null,
  nextOn: null,
  monthDays: null,
  varies: null,
  amount: null,
  dayChosen: false,
});

/** Give the rhythm if the owner chose between two that fit. */
export const editSuggestion = (
  s: PaydaySuggestion,
  chosen = s.rhythm,
): PaydayDraft => ({
  ...newPayday(""),
  deposits: ids(s.deposits),
  notDeposits: s.not_deposits,
  rhythm: chosen,
  nextOn: chosen === s.rhythm ? s.next_on : null,
  monthDays: chosen === s.rhythm ? s.month_days : null,
  varies: s.varies,
});

/** What is stored when a suggestion is right as it is. */
export const confirmed = (s: PaydaySuggestion): PaydayChoice => ({
  deposits: ids(s.deposits),
  not_deposits: s.not_deposits,
  rhythm: s.rhythm,
  next_on: s.next_on,
  month_days: s.month_days,
  varies: s.varies,
  amount: null,
  paused_on: null,
  skipped: [],
});

/** What is stored now, to change one thing about it or to bring it back. */
export const stored = (p: Payday): PaydayChoice => ({
  deposits: p.picked,
  not_deposits: p.not_deposits,
  rhythm: p.rhythm,
  next_on: p.due_on,
  month_days: p.month_days,
  varies: p.varies,
  // It says which deposit fits, so without it one that arrived could go.
  amount: p.typed_amount,
  paused_on: p.paused_on,
  skipped: p.skipped,
});

/** Brings a payday back. A deposit that another one has since then stays there. */
export async function undoPayday(
  source: PaydaySource,
  before: Payday,
  now: readonly Payday[],
): Promise<PaydayResult> {
  const taken = new Set(
    now.flatMap((p) => (p.id === before.id ? [] : p.all_deposits)),
  );
  const payday = stored(before);
  const deposits = payday.deposits.filter((id) => !taken.has(id));
  if (!deposits.length)
    return {
      ok: false,
      error: "Another payday has all of these deposits now.",
    };
  return source.save({ id: before.id, payday: { ...payday, deposits } });
}

export const skipNext = (p: Payday, day: string): PaydayChoice => ({
  ...stored(p),
  skipped: [...p.skipped, day],
});
export const expectAgain = (p: Payday, day: string): PaydayChoice => ({
  ...stored(p),
  skipped: p.skipped.filter((other) => other !== day),
});
export const pause = (p: Payday): PaydayChoice => ({
  ...stored(p),
  paused_on: localToday(),
});

/** The skipped days that can still be expected again. */
export const comingSkips = (p: Payday, today = localToday()) =>
  p.open_skips.filter((day) => day >= today);

/** Starts at the next day, so that nothing seems to have been missed meanwhile. */
export const resume = (p: Payday, today = localToday()): PaydayChoice => ({
  ...stored(p),
  deposits: allOf(p),
  // Only one that still waits for its deposit is meant for the next day.
  amount: p.amount,
  // A skipped day before that one can still be expected again.
  next_on: [p.following, ...comingSkips(p, today)].sort()[0] ?? p.following,
  paused_on: null,
});

export const changePayday = (p: Payday): PaydayDraft => ({
  id: p.id,
  deposits: allOf(p),
  notDeposits: p.not_deposits,
  rhythm: p.rhythm,
  // One that is late stays late.
  nextOn: p.late_on ?? p.following,
  monthDays: p.month_days,
  varies: p.varies,
  amount: p.amount,
  dayChosen: false,
});

export const choosePayDay = (
  draft: PaydayDraft,
  nextOn: string,
): PaydayDraft => ({ ...draft, nextOn, dayChosen: true });

export const chooseOtherDay = (
  draft: PaydayDraft,
  days: { next: number; other: number },
  nextOn: string,
): PaydayDraft => ({
  ...draft,
  nextOn,
  // Two days go with no other rhythm, also when it was only suggested.
  rhythm: "twice_a_month",
  monthDays: [days.next, days.other].sort((a, b) => a - b),
  dayChosen: true,
});

export const choosePayRhythm = (
  draft: PaydayDraft,
  rhythm: PayRhythm,
): PaydayDraft => ({
  ...draft,
  rhythm,
  nextOn: draft.dayChosen ? draft.nextOn : null,
  monthDays: null,
});

/** The deposits that are ticked, also before the preview follows. */
export function includedDeposits(
  draft: PaydayDraft,
  preview: PaydayPreview,
): Set<string> {
  const all = new Set(ids(preview.matches));
  for (const id of draft.notDeposits) all.delete(id);
  for (const id of draft.deposits) all.add(id);
  return all;
}

/** Null when it is the last one, because nothing would say from whom the pay is. */
export function tickDeposit(
  draft: PaydayDraft,
  preview: PaydayPreview,
  id: string,
): PaydayDraft | null {
  const all = includedDeposits(draft, preview);
  const row = [...preview.matches, ...preview.others].find((r) => r.id === id);
  // One that is as new as the last one can be the payday that was expected.
  const last = preview.payday.deposits[0]?.posted_on ?? "";
  const moves = row && row.posted_on >= last && !draft.dayChosen;
  const next = moves ? { ...draft, nextOn: null, monthDays: null } : draft;
  if (!all.has(id))
    return {
      ...next,
      deposits: [...draft.deposits, id],
      notDeposits: draft.notDeposits.filter((other) => other !== id),
    };
  all.delete(id);
  const [first] = all;
  if (first === undefined) return null;
  const deposits = draft.deposits.filter((other) => other !== id);
  return {
    ...next,
    deposits: deposits.length ? deposits : [first],
    notDeposits: [...draft.notDeposits, id],
  };
}

const monthEnd = (day: string) =>
  new Date(Date.UTC(+day.slice(0, 4), +day.slice(5, 7), 0)).getUTCDate();

/** The other day of two in a month, and the one that the next payday is on. */
export function bothDays(nextOn: string, monthDays: readonly number[]) {
  const [first, second] = monthDays;
  if (first === undefined || second === undefined || !nextOn) return null;
  const day = +nextOn.slice(8);
  const isFirst = Math.min(first, monthEnd(nextOn)) === day;
  return isFirst
    ? { next: first, other: second }
    : { next: second, other: first };
}

/** The API takes two days that are about half a month apart. */
export const otherDays = (next: number) =>
  Array.from({ length: 31 }, (_, i) => i + 1).filter((day) => {
    const apart = Math.abs(day - next);
    return apart >= 10 && apart <= 21;
  });

/** The two days that the owner set, if the next payday is on one of them. */
export const setDays = ({ nextOn, monthDays }: PaydayDraft) =>
  monthDays?.some(
    (day) => nextOn && Math.min(day, monthEnd(nextOn)) === +nextOn.slice(8),
  )
    ? monthDays
    : null;

const ORDINAL = new Intl.PluralRules("en", { type: "ordinal" });
const ENDINGS: Record<string, string> = { one: "st", two: "nd", few: "rd" };
export const monthDay = (day: number) =>
  day === 31 ? "last day" : day + (ENDINGS[ORDINAL.select(day)] ?? "th");

/** Such as "Twice a month, on the 15th and last day". */
export function often({
  rhythm,
  month_days,
}: Pick<Payday, "rhythm" | "month_days">) {
  const name = payRhythms[rhythm];
  return month_days.length
    ? `${name}, on the ${month_days.map(monthDay).join(" and ")}`
    : name;
}

/** When the next one is expected, and why one is not. */
export function status(p: Payday): string {
  const next = p.next_on ? `next ${dayLabel(p.next_on)}` : "";
  const day = p.late_on && dayLabel(p.late_on);
  switch (p.state) {
    case "late":
      return `Not here since ${day}, ${next}`;
    case "unknown":
      return `No news from the account since ${day}, ${next}`;
    case "paused":
      return "Paused";
    case "stopped":
      return p.deposits[0]
        ? `Stopped, last came ${dayLabel(p.deposits[0].posted_on)}`
        : "Stopped";
    default:
      // The server’s day can have ended before it has here.
      if (day) return `Expected ${day}, ${next}`;
      return next[0]?.toUpperCase() + next.slice(1);
  }
}

/** What is saved, once everything is known. */
export function readPayday(
  draft: PaydayDraft,
  preview: PaydayPreview,
  before?: Payday,
): PaydayChoice | null {
  const { payday } = preview;
  const ticked = includedDeposits(draft, preview);
  const next_on = draft.nextOn ?? payday.due_on;
  const varies = draft.varies ?? payday.varies;
  const amount =
    varies || draft.amount === null ? null : readAmount(draft.amount);
  if (!next_on || (!varies && draft.amount !== null && !amount)) return null;
  return {
    // All that are ticked, so that a later change can't lose one of them. The newest
    // come first.
    deposits: unique(
      ids(preview.matches).filter((id) => ticked.has(id)),
      [...draft.deposits],
    ),
    not_deposits: [...draft.notDeposits],
    rhythm: draft.rhythm ?? payday.rhythm,
    next_on,
    month_days: [...(setDays(draft) ?? payday.month_days)],
    varies,
    amount,
    paused_on: before?.paused_on ?? null,
    // The day that is chosen as the next one is expected.
    skipped: (before?.skipped ?? []).filter((day) => day > next_on),
  };
}
