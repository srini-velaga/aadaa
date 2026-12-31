import { ChevronRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import {
  dayLabel,
  periodName,
  type Recap,
  type Target,
} from "../cash-flow-view/model";
import { money, signed } from "../overview/format";
import { linkTo, type OpenTransactions } from "../overview/period";
import { linkClass } from "../overview/tile";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { Expandable, WhatChanged } from "./what-changed";

const heading = "text-xl font-bold tracking-tight";

/** Why there is no comparison. */
function reason(recap: Recap, before?: Recap) {
  if (recap.kept === null)
    return "We can’t compare full months or calculate what you kept.";
  if (recap.change) return null;
  return before
    ? "Nothing to compare with. It takes two months in a row that are known from start to end."
    : "This is the oldest recap, so nothing is compared here.";
}

/** Why the amounts can still be other ones. What is missing stands beside the total. */
function Notes({ recap, before }: { recap: Recap; before?: Recap }) {
  const month = periodName(recap.month, true);
  const notes = [
    reason(recap, before),
    recap.undecided &&
      `Some transactions of ${month} are pending or need an answer from you, so these amounts can still change.`,
    recap.change &&
      !recap.undecided &&
      before?.undecided &&
      `Some transactions of ${periodName(before.month, true)} are pending or need an answer from you, so the comparison can still change.`,
    recap.other_currencies &&
      `Transactions of ${month} in other currencies are not counted.`,
    recap.unsaved &&
      "Some bank transactions could not be saved, so these amounts can be wrong.",
  ].filter(Boolean);
  return (
    notes.length > 0 && (
      <div className="mt-2 max-w-prose space-y-2 text-sm leading-6 text-muted">
        {notes.map((note) => (
          <p key={String(note)}>{note}</p>
        ))}
      </div>
    )
  );
}

function Figure({
  href,
  label,
  note,
  amount,
  remember,
}: {
  href: string;
  label: string;
  note: ReactNode;
  amount: string;
  remember: () => void;
}) {
  return (
    <Link
      prefetch={false}
      href={href}
      onNavigate={remember}
      className="-mx-2 flex min-h-14 items-center gap-2 rounded-xl px-2 py-2 hover:bg-page focus-visible:outline-2 focus-visible:outline-ink"
    >
      <span className="flex min-w-0 grow flex-wrap items-center justify-between gap-x-3">
        <span>
          <span className="font-semibold">{label}</span>
          <span className="block text-sm text-muted">{note}</span>
        </span>
        <span className="ml-auto font-bold tabular-nums">{amount}</span>
      </span>
      <ChevronRight aria-hidden size={18} className="shrink-0 text-muted" />
    </Link>
  );
}

function Balances({
  recap: { month, net_worth: moved, rewards },
  remember,
}: {
  recap: Recap;
  remember: () => void;
}) {
  /** The last day of the month before, or of this one. */
  const lastDay = (at: 0 | 1) => {
    const day = new Date(month + "-01");
    day.setUTCMonth(day.getUTCMonth() + at, 0);
    return dayLabel(day.toISOString().slice(0, 10));
  };
  return (
    <ul className="mt-1 divide-y divide-ink/10">
      <li>
        {moved ? (
          <>
            <Figure
              href="/overview"
              label="Net worth change"
              note={`${dayLabel(moved.since)} – ${dayLabel(moved.day)}${moved.partial ? " (partial)" : ""}`}
              amount={signed(moved.change, money(moved.change))}
              remember={remember}
            />
            {(moved.partial || moved.oldest_balance) && (
              <p className="pb-3 text-sm leading-6 text-muted">
                {moved.partial &&
                  "An account is left out, because its balance is not known on those days or is in another currency. "}
                {moved.oldest_balance &&
                  `The oldest balance in it is from ${date(moved.oldest_balance)}.`}
              </p>
            )}
          </>
        ) : (
          <Expandable label="Net worth change unavailable">
            Balances for the same accounts are needed on {lastDay(0)} and{" "}
            {lastDay(1)}.
          </Expandable>
        )}
      </li>
      {rewards !== null && (
        <li>
          <Figure
            href="/overview#accounts"
            label="Card rewards"
            note="Estimated"
            amount={`About ${money(rewards)}`}
            remember={remember}
          />
        </li>
      )}
    </ul>
  );
}

/** What a finished month adds to its cash flow, which already says what was kept. */
export function MonthRecap({
  recap,
  before,
  show,
  onOpen,
  remember,
}: {
  recap: Recap;
  /** The month before it. */
  before?: Recap;
  /** Opens the cash flow of a month. */
  show: (target: Target, focus: () => void) => void;
  onOpen?: OpenTransactions;
  /** Called before the page is left, so that Back comes to this month. */
  remember: () => void;
}) {
  const month = periodName(recap.month, true);
  const compared = recap.change?.parts && before;
  return (
    <section
      aria-label={month + " recap"}
      className="@container rounded-[1.75rem] bg-white p-5 wrap-anywhere sm:p-7"
    >
      <div className="grid gap-x-9 gap-y-6 @min-[38rem]:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <div>
          <h2 className={heading}>
            {compared
              ? `What changed since ${periodName(before.month, true)}`
              : `${month} recap`}
          </h2>
          <Notes recap={recap} before={before} />
          {compared && (
            <WhatChanged recap={recap} before={before} show={show} />
          )}
          <TransactionsLink recap={recap} onOpen={onOpen} remember={remember} />
        </div>
        <div>
          <h2 className={heading}>Balances &amp; rewards</h2>
          <Balances recap={recap} remember={remember} />
        </div>
      </div>
    </section>
  );
}

function TransactionsLink({
  recap,
  onOpen,
  remember,
}: {
  recap: Recap;
  onOpen?: OpenTransactions;
  remember: () => void;
}) {
  const link = linkTo([{ period: recap.month }], onOpen);
  return (
    <Link
      prefetch={false}
      href={link.href}
      onNavigate={() => {
        remember();
        link.onNavigate?.();
      }}
      className={
        linkClass + " mt-2 inline-flex min-h-11 items-center font-semibold"
      }
    >
      View {periodName(recap.month, true)} transactions
    </Link>
  );
}
