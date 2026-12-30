"use client";

import type { components } from "@finance/api-client";
import { ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { Fragment, useRef, type Ref } from "react";
import { useCategories } from "../category-list";
import {
  dayLabel,
  magnitude,
  periodName,
  type Target,
} from "../cash-flow-view/model";
import { PossibleCopies, type AccountNames } from "../overview/coverage";
import { exactMoney, money, signed } from "../overview/format";
import { OneSidedRows } from "../overview/transfers";
import { linkTo, type OpenTransactions } from "../overview/period";
import { BigAmount, linkClass } from "../overview/tile";
import {
  accountName,
  amountDirection,
  categoryLabel,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import { both, WhatChanged } from "./what-changed";

export type Recaps = components["schemas"]["Recaps"];
export type Recap = Recaps["months"][number];

const change = (amount: string) => signed(amount, money(amount));

/** A whole percentage. Something under one is not nothing. */
function share(percent: string) {
  const whole = Math.round(Number(percent));
  return whole || !Number(percent) ? `${whole}%` : "under 1%";
}

/** What was kept, or why nothing can be said about it. */
function Result({ recap }: { recap: Recap }) {
  const { kept, month, percent } = recap;
  if (kept === null)
    return (
      <p className="mt-4 text-2xl font-extrabold tracking-tight sm:text-4xl">
        Not all of {periodName(month, true)} is known
      </p>
    );
  const over = amountDirection(kept) === "out";
  return (
    <>
      <p className="mt-4 font-semibold">
        {over ? "You overspent" : "You kept"}
      </p>
      <p className="mt-1">
        <BigAmount amount={magnitude(kept)} className="text-4xl sm:text-6xl" />
      </p>
      {percent !== null && (
        <p className="mt-2 text-muted">{share(percent)} of income</p>
      )}
    </>
  );
}

const row =
  "flex min-h-14 w-full items-center gap-2 rounded-xl py-2 text-left hover:bg-page focus-visible:outline-2 focus-visible:outline-ink";

function Entry({
  label,
  note,
  amount,
}: {
  label: string;
  note?: string | false;
  amount: string;
}) {
  return (
    <>
      <span className="flex min-w-0 grow flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">{label}</span>
        <span className="ml-auto font-bold tabular-nums">{amount}</span>
        {note && <span className="basis-full text-sm text-muted">{note}</span>}
      </span>
      <ChevronRight aria-hidden size={18} className="shrink-0 text-muted" />
    </>
  );
}

function Notes({
  recap,
  before,
  accounts,
}: {
  recap: Recap;
  before?: Recap;
  accounts: AccountNames;
}) {
  const month = periodName(recap.month, true);
  const names = accounts
    ? recap.missing.map((id) => accountName(id, accounts))
    : ["an account"];
  return (
    <>
      {recap.missing.length > 0 && (
        <p>
          Part of {month} is missing from{" "}
          {new Intl.ListFormat("en-US").format(names)}. That may need a new
          sign-in or a newer file.
        </p>
      )}
      {recap.undecided && (
        <p>
          Some transactions of {month} are pending or need an answer from you,
          so these amounts can still change.
        </p>
      )}
      {recap.change && !recap.undecided && before?.undecided && (
        <p>
          Some transactions of {periodName(before.month, true)} are pending or
          need an answer from you, so the comparison can still change.
        </p>
      )}
      {recap.other_currencies && (
        <p>Transactions of {month} in other currencies are not counted.</p>
      )}
      {recap.unsaved && (
        <p>
          Some bank transactions could not be saved, so these amounts can be
          wrong.
        </p>
      )}
    </>
  );
}

const cell = "py-2 pl-2 text-right whitespace-nowrap tabular-nums sm:pl-3";

function Row({
  name,
  note,
  amount,
  before,
  change,
  part = false,
}: {
  name: string;
  note?: string;
  amount: string | null;
  /** Left out where there is no comparison. */
  before?: string | null;
  change?: string | null;
  /** Whether it is one of those that make up the row above them. */
  part?: boolean;
}) {
  const weight = part ? "font-normal" : "font-semibold";
  return (
    <tr className="border-b border-ink/10 align-top">
      <th
        scope="row"
        className={`min-w-20 py-2 break-words ${weight} ${part ? "pl-2 sm:pl-3" : ""}`}
      >
        {name}
        {note && <span className="block font-normal text-muted">{note}</span>}
      </th>
      <td className={`${cell} ${weight}`}>{exactMoney(amount)}</td>
      {before != null && change != null && (
        <>
          <td className={`${cell} ${weight}`}>{exactMoney(before)}</td>
          <td className={`${cell} ${weight}`}>
            {signed(change, exactMoney(change))}
          </td>
        </>
      )}
    </tr>
  );
}

function Details({
  recap,
  before,
  ref,
}: {
  recap: Recap;
  before?: Recap;
  ref: Ref<HTMLDetailsElement>;
}) {
  const categories = useCategories();
  const { change: changes, net_worth: worth } = recap;
  const parts = changes?.parts;
  const compared = changes ? before : undefined;
  return (
    <details ref={ref} className="mt-3 border-t border-ink/10 pt-2">
      <summary className="min-h-11 cursor-pointer rounded-md py-2.5 leading-6 font-semibold focus-visible:outline-2 focus-visible:outline-ink">
        View details
      </summary>
      <div
        role="region"
        aria-label={`${periodName(recap.month)} table`}
        tabIndex={0}
        className="overflow-x-auto rounded-md text-xs sm:text-sm focus-visible:outline-2 focus-visible:outline-ink"
      >
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-muted">
              <th scope="col" className="py-2">
                <span className="sr-only">Figure</span>
              </th>
              <th scope="col" className={cell}>
                {periodName(recap.month, true)}
              </th>
              {compared && (
                <>
                  <th scope="col" className={cell}>
                    {periodName(compared.month, true)}
                  </th>
                  <th scope="col" className={cell}>
                    Change
                  </th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {(["income", "spending", "kept"] as const).map((name) => (
              <Fragment key={name}>
                <Row
                  name={name[0].toUpperCase() + name.slice(1)}
                  amount={recap[name]}
                  before={compared && compared[name]}
                  change={changes?.[name]}
                />
                {compared &&
                  name === "income" &&
                  parts?.sources.map((source, index) => (
                    <Row
                      key={index}
                      {...source}
                      name={source.name ?? "No name"}
                      part
                    />
                  ))}
                {compared &&
                  name === "spending" &&
                  parts?.categories.map(({ category, party, ...amounts }) => (
                    <Row
                      key={category}
                      {...amounts}
                      name={categoryLabel(category, categories)}
                      note={party && !party.alone ? both(party) : undefined}
                      part
                    />
                  ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 space-y-2 text-sm leading-6 text-muted">
        {!compared && (
          <p>
            {before
              ? "Nothing to compare with. It takes two months in a row that are known from start to end."
              : "This is the earliest month here, so it is not compared."}
          </p>
        )}
        <p>
          {worth
            ? `Net worth goes from ${date(worth.since)} to ${date(worth.day)}.${
                worth.oldest_balance
                  ? ` The oldest balance in it is from ${date(worth.oldest_balance)}.`
                  : ""
              }${
                worth.partial
                  ? " An account is left out, because its balance is not known on those days or is in another currency."
                  : ""
              } It also changes with prices and with what isn’t counted here, so it is not what you kept.`
            : "A change of net worth needs balances of the same accounts at the start and the end of the month."}
        </p>
        {recap.rewards !== null && (
          <p>
            Card rewards are an estimate from your purchases, and are not part
            of your income.
          </p>
        )}
      </div>
    </details>
  );
}

const arrow =
  "grid size-11 shrink-0 place-items-center rounded-full hover:bg-page focus-visible:outline-2 focus-visible:outline-ink disabled:text-muted";

/** A short review of one finished month, with the earlier ones behind the arrows. */
export function Review({
  recaps: { months, warnings },
  accounts = null,
  month,
  choose,
  show,
  onOpen,
  remember,
}: {
  recaps: Recaps;
  accounts?: AccountNames;
  /** YYYY-MM. The newest month without it, or when it isn't there anymore. */
  month?: string;
  choose: (month: string) => void;
  /** Opens the cash flow of a month. */
  show: (target: Target, focus: () => void) => void;
  onOpen?: OpenTransactions;
  /** Called before the page is left, so that Back comes to this month. */
  remember: (month: string) => void;
}) {
  const details = useRef<HTMLDetailsElement>(null);
  const at = Math.max(
    months.findIndex((each) => each.month === month),
    0,
  );
  const recap = months[at];
  if (!recap)
    return (
      <section
        aria-label="Monthly review"
        className="rounded-[1.75rem] bg-white p-5 sm:p-7"
      >
        <h2 className="text-xl font-bold tracking-tight">Monthly review</h2>
        <p className="mt-3 max-w-prose text-sm leading-6 text-muted">
          Your first review comes when a month with transactions is over.
        </p>
      </section>
    );
  const { change: changes, net_worth: moved } = recap;
  const before = months[at + 1];
  const versus =
    changes && before ? ` vs ${periodName(before.month, true)}` : "";
  const open = (button: HTMLButtonElement) =>
    show({ period: recap.month, compare: false }, () => button.focus());
  function openDetails() {
    if (!details.current) return;
    details.current.open = true;
    details.current.querySelector("summary")?.focus();
  }
  const step = (by: number) => () => choose(months[at + by].month);
  return (
    <section
      aria-label="Monthly review"
      className="min-h-140 rounded-[1.75rem] bg-white p-5 wrap-anywhere sm:p-7"
    >
      <div className="flex items-center justify-between gap-2">
        <h2
          aria-live="polite"
          className="text-xl font-bold tracking-tight sm:text-2xl"
        >
          {periodName(recap.month)} in review
        </h2>
        <div className="-mr-2 flex">
          <button
            aria-label="Earlier month"
            className={arrow}
            disabled={at === months.length - 1}
            onClick={step(1)}
          >
            <ChevronLeft size={20} />
          </button>
          <button
            aria-label="Later month"
            className={arrow}
            disabled={at === 0}
            onClick={step(-1)}
          >
            <ChevronRight size={20} />
          </button>
        </div>
      </div>
      <Result recap={recap} />
      <div className="mt-3 space-y-2 text-sm leading-6 text-muted">
        <PossibleCopies warnings={warnings} />
        <Notes recap={recap} before={before} accounts={accounts} />
        <OneSidedRows
          key={recap.month}
          rows={recap.one_sided}
          accounts={accounts}
        />
      </div>
      <ul className="mt-4 divide-y divide-ink/10">
        {(["income", "spending"] as const).map((name) => (
          <li key={name}>
            <button
              aria-haspopup="dialog"
              className={row}
              onClick={(event) => open(event.currentTarget)}
            >
              <Entry
                label={name === "income" ? "Income" : "Spending"}
                note={changes ? change(changes[name]) + versus : undefined}
                amount={money(recap[name])}
              />
            </button>
          </li>
        ))}
        <li>
          <Link
            prefetch={false}
            href="/overview"
            onNavigate={() => remember(recap.month)}
            className={row}
          >
            <Entry
              label="Net worth change"
              note={
                moved
                  ? `${dayLabel(moved.since)} to ${date(moved.day)}${moved.partial ? " (partial)" : ""}`
                  : "The balances at both ends can’t be compared"
              }
              amount={moved ? change(moved.change) : "–"}
            />
          </Link>
        </li>
        {recap.rewards !== null && (
          <li>
            <Link
              prefetch={false}
              href="/overview#accounts"
              onNavigate={() => remember(recap.month)}
              className={row}
            >
              <Entry
                label="Card rewards"
                note="Estimate"
                amount={`About ${money(recap.rewards)}`}
              />
            </Link>
          </li>
        )}
      </ul>
      {before && (
        <WhatChanged
          recap={recap}
          before={before}
          show={show}
          openDetails={openDetails}
        />
      )}
      <TransactionsLink recap={recap} onOpen={onOpen} remember={remember} />
      <Details key={recap.month} ref={details} recap={recap} before={before} />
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
  remember: (month: string) => void;
}) {
  const link = linkTo([{ period: recap.month }], onOpen);
  return (
    <Link
      prefetch={false}
      href={link.href}
      onNavigate={() => {
        remember(recap.month);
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
