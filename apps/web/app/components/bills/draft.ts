import type { components } from "@finance/api-client";
import type { Payment, Recurring } from "../overview/payments";

type Schema = components["schemas"];
export type Rhythm = Payment["rhythm"];
export type BillPreview = Schema["BillPreview"];
export type BillSchedule = Schema["BillSchedule"];

/** What the owner chose so far. Null asks for a suggestion. */
export interface Draft {
  /** Of the schedule that is being changed. Null for a new one. */
  id: string | null;
  payments: readonly string[];
  notPayments: readonly string[];
  rhythm: Rhythm | null;
  /** Empty while no whole date is typed. */
  nextOn: string | null;
  varies: boolean | null;
  amount: string | null;
  /** Until the owner chooses a day. The 31st can stand behind the 28th. */
  monthDay: number | null;
  /** Whether the owner chose the day, so that nothing else changes it. */
  dayChosen: boolean;
}

export type PreviewBill = (draft: Draft) => Promise<
  | { ok: true; preview: BillPreview }
  | {
      ok: false;
      error: string;
      /** The same question gets the same answer. */
      refused?: boolean;
    }
>;
export type BillResult =
  { ok: true; list: Recurring } | { ok: false; error: string };
export type SaveBillInput = { id: string; schedule: BillSchedule };
export interface BillSource {
  preview: PreviewBill;
  save: (input: SaveBillInput) => Promise<BillResult>;
  remove: (id: string) => Promise<BillResult>;
}

export const newBill = (transactionId: string): Draft => ({
  id: null,
  payments: [transactionId],
  notPayments: [],
  rhythm: null,
  nextOn: null,
  varies: null,
  amount: null,
  monthDay: null,
  dayChosen: false,
});

/** What the owner typed is in use until a payment arrives after it. */
function typedAmount({ schedule, expected, varies }: Payment) {
  return !varies && schedule?.amount === expected ? expected : null;
}

/** One that was found automatically becomes the owner's when it is saved. */
export function changeBill(payment: Payment): Draft {
  const { schedule } = payment;
  return {
    id: schedule ? payment.id : null,
    payments: schedule?.payments ?? payment.transactions.map(({ id }) => id),
    notPayments: schedule?.not_payments ?? [],
    rhythm: payment.rhythm,
    nextOn: payment.next_on,
    varies: payment.varies,
    amount: typedAmount(payment),
    monthDay: schedule?.month_day ?? null,
    dayChosen: false,
  };
}

export const chooseDay = (draft: Draft, nextOn: string): Draft => ({
  ...draft,
  nextOn,
  monthDay: null,
  dayChosen: true,
});

/** Asks for another day after a change that can move it. */
const freeDay = (draft: Draft): Draft =>
  draft.dayChosen ? draft : { ...draft, nextOn: null, monthDay: null };

export const chooseRhythm = (draft: Draft, rhythm: Rhythm): Draft =>
  freeDay({ ...draft, rhythm });

/** The payments that are ticked, also before the preview follows. */
export function included(draft: Draft, preview: BillPreview): Set<string> {
  const ids = new Set(preview.matches.map(({ id }) => id));
  for (const id of draft.notPayments) ids.delete(id);
  for (const id of draft.payments) ids.add(id);
  return ids;
}

/** Null when it is the last one, because nothing would say whom the bill is from. */
export function tick(
  draft: Draft,
  preview: BillPreview,
  id: string,
): Draft | null {
  const ids = included(draft, preview);
  const row = [...preview.matches, ...preview.others].find((r) => r.id === id);
  // One that is as new as the last one can be the payment that was expected.
  const newest = row && row.posted_on >= preview.payment.last_on;
  const moved = newest ? freeDay(draft) : draft;
  if (!ids.has(id))
    return {
      ...moved,
      payments: [...draft.payments, id],
      notPayments: draft.notPayments.filter((other) => other !== id),
    };
  ids.delete(id);
  const [next] = ids;
  if (next === undefined) return null;
  const payments = draft.payments.filter((other) => other !== id);
  return {
    ...moved,
    payments: payments.length ? payments : [next],
    notPayments: [...draft.notPayments, id],
  };
}

/** The API takes no more. Older ones that fit belong to the bill anyway. */
const MAX_PICKED = 200;
const AMOUNT = /^\d{1,12}(\.\d{1,2})?$/;
/** Null when it is not a price. */
export function readAmount(typed: string): string | null {
  const amount = typed.replace(/[$,\s]/g, "");
  return AMOUNT.test(amount) && Number(amount) > 0 ? amount : null;
}

/** What is saved, once everything is known. */
export function readSchedule(
  draft: Draft,
  preview: BillPreview,
): BillSchedule | null {
  const { payment } = preview;
  const ticked = included(draft, preview);
  const next_on = draft.nextOn ?? payment.next_on;
  const varies = draft.varies ?? payment.varies;
  const amount =
    varies || draft.amount === null ? null : readAmount(draft.amount);
  if (!next_on || (!varies && draft.amount !== null && !amount)) return null;
  return {
    // All that are ticked, so that a later change can't lose one of them. The newest
    // come first.
    payments: [
      ...new Set([
        ...preview.matches.map(({ id }) => id).filter((id) => ticked.has(id)),
        ...draft.payments,
      ]),
    ].slice(0, MAX_PICKED),
    not_payments: [...draft.notPayments],
    rhythm: draft.rhythm ?? payment.rhythm,
    next_on,
    varies,
    amount,
    stopped_on: null,
    month_day:
      draft.nextOn === null
        ? (payment.schedule?.month_day ?? null)
        : draft.monthDay,
  };
}

/** The schedule that a payment has, to stop it or to bring it back. */
function currentSchedule(payment: Payment): BillSchedule | null {
  const { schedule, rhythm, varies } = payment;
  return (
    schedule && {
      // Also the older ones that joined by themselves, so that no other schedule can
      // take them. The newest come first.
      payments: [
        ...new Set([
          ...payment.transactions.map(({ id }) => id),
          ...schedule.payments,
          ...schedule.all_payments,
        ]),
      ].slice(0, MAX_PICKED),
      not_payments: schedule.not_payments,
      rhythm,
      next_on: payment.next_on ?? schedule.due_on,
      varies,
      amount: typedAmount(payment),
      stopped_on: schedule.stopped_on,
      month_day: schedule.month_day,
    }
  );
}

/** The day where the owner is. */
const localToday = () => new Intl.DateTimeFormat("en-CA").format(new Date());

export function stopBill(source: BillSource, payment: Payment) {
  const schedule = currentSchedule(payment);
  return schedule
    ? source.save({
        id: payment.id,
        schedule: { ...schedule, stopped_on: localToday() },
      })
    : null;
}

/**
 * Puts back what a change replaced. Without a schedule, it is found by itself again.
 * `now` is what there is since. A payment that another schedule took stays there.
 */
export async function undoBill(
  source: BillSource,
  id: string,
  before?: Payment,
  now: readonly Payment[] = [],
): Promise<BillResult> {
  const schedule = before && currentSchedule(before);
  if (!schedule) return source.remove(id);
  const taken = new Set(
    now.flatMap((payment) =>
      payment.id === id ? [] : (payment.schedule?.all_payments ?? []),
    ),
  );
  const payments = schedule.payments.filter((payment) => !taken.has(payment));
  if (!payments.length)
    return {
      ok: false,
      error: "Another recurring payment has all of these payments now.",
    };
  return source.save({ id, schedule: { ...schedule, payments } });
}
