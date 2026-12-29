import { Repeat } from "lucide-react";
import type { Payment, Recurring } from "../overview/payments";

/** By transaction. */
export type Repeats = ReadonlyMap<string, Payment>;

export const rhythmNames: Record<Payment["rhythm"], string> = {
  weekly: "Weekly",
  every_two_weeks: "Every two weeks",
  monthly: "Monthly",
  quarterly: "Quarterly",
  twice_a_year: "Twice a year",
  yearly: "Yearly",
};

/**
 * Only the payments that the API put in a series, never a guess from the name. Without a
 * schedule it lists the newest 12, and one that the owner dropped repeats no more.
 */
export function repeatsOf(list?: Recurring | null): Repeats {
  return new Map(
    (list?.payments ?? [])
      .filter((payment) => !payment.dropped)
      .flatMap((payment) =>
        [
          ...payment.transactions.map(({ id }) => id),
          ...(payment.schedule?.all_payments ?? []),
        ].map((id) => [id, payment] as const),
      ),
  );
}

export function RepeatMark({ payment }: { payment: Payment }) {
  return (
    <span>
      <Repeat size={12} aria-hidden className="mr-0.5 inline align-[-1px]" />
      <span className="sr-only">Repeats </span>
      {rhythmNames[payment.rhythm]}
      {payment.stopped && ", stopped"}
    </span>
  );
}
