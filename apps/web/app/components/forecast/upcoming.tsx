import { ChevronRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { dayLabel } from "../cash-flow-view/model";
import { money } from "../overview/format";
import {
  merchant,
  paymentLink,
  recurringPath,
  type OpenPayment,
  type Recurring,
} from "../overview/payments";
import { Tile } from "../overview/tile";

export const UPCOMING = "Upcoming";
const DAYS = 30;

/** One tile for all that has a day, the same with and without an account. */
export function UpcomingTile({
  note = "Next 30 days",
  recurring,
  open,
  children,
}: {
  note?: string;
  recurring?: Recurring;
  open?: OpenPayment;
  children: ReactNode;
}) {
  return (
    <Tile
      name={UPCOMING}
      note={note}
      link={
        recurring?.payments.length
          ? { href: recurringPath, label: "All recurring" }
          : undefined
      }
    >
      {children}
      {/* The demo is the same for everyone, so nothing can be set there. */}
      {open && (
        <Link
          href="/transactions"
          className="mt-1 flex min-h-11 items-center self-start text-sm text-muted underline underline-offset-4 focus-visible:outline-2"
        >
          Missing a bill? Add it from Transactions
        </Link>
      )}
    </Tile>
  );
}

export function DateBox({ day }: { day: string }) {
  const [month, date] = dayLabel(day).split(" ");
  return (
    <span className="w-11 shrink-0 rounded-xl bg-page py-1.5 text-center text-xs leading-4 font-semibold group-hover:bg-white group-aria-expanded:bg-white">
      {month}{" "}
      <span className="block text-base leading-5 font-bold">{date}</span>
    </span>
  );
}

export const upcomingRow =
  "group flex min-h-15 w-full items-center gap-3 rounded-[1.125rem] px-3 py-2 text-left hover:bg-page focus-visible:outline-2";

/**
 * What is due in the next 30 days, whatever account pays it. The demo ends on the day of
 * its last transactions, not today.
 */
export function billsSoon(
  { as_of, payments, upcoming, upcoming_from }: Recurring,
  demo = false,
) {
  // An older API does not say the day.
  const day =
    (upcoming_from as string | undefined) ??
    (demo
      ? payments.reduce(
          (last, each) => (each.last_on > last ? each.last_on : last),
          "",
        )
      : as_of);
  if (!day) return [];
  const last = new Date(Date.parse(day) + DAYS * 86_400_000)
    .toISOString()
    .slice(0, 10);
  const known = new Map(payments.map((each) => [each.id, each]));
  return upcoming.flatMap((due) => {
    const payment = known.get(due.id);
    // Without the day of the list, nobody knows that one is late.
    const late = !!upcoming_from && due.due_on < upcoming_from;
    return payment && due.due_on <= last ? [{ due, payment, late }] : [];
  });
}

/** Bills alone, for what no account shows. */
export function Bills({
  soon,
  open,
}: {
  soon: ReturnType<typeof billsSoon>;
  open?: OpenPayment;
}) {
  if (!soon.length)
    return (
      <p className="mt-2 text-sm text-muted">
        No scheduled bills in the next 30 days.
      </p>
    );
  return (
    <ul aria-label="Scheduled bills" className="-mx-3 mt-2">
      {soon.map(({ due, payment, late }) => (
        <li key={due.id + due.due_on}>
          <Link {...paymentLink(due.id, open)} className={upcomingRow}>
            <DateBox day={due.due_on} />
            <span className="min-w-0 flex-1">
              <span className="block font-semibold">
                {merchant(payment.name)}
              </span>
              <span className="block text-sm text-muted">
                Scheduled bill{late && `, was due ${dayLabel(due.due_on)}`}
              </span>
            </span>
            <span className="text-right font-bold tabular-nums">
              {payment.varies && "about "}
              {money("-" + due.amount)}
            </span>
            <ChevronRight
              aria-hidden
              size={20}
              className="shrink-0 text-muted"
            />
          </Link>
        </li>
      ))}
    </ul>
  );
}
