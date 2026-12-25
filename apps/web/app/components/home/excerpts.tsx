import { ArrowRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { categories } from "../../(shell)/transactions/filters";
import { AccountIcon } from "../account-icon";
import { balanceLabel } from "../accounts/balance-label";
import { CategoryIcon } from "../category";
import {
  axisFormatter,
  coverageOfAccount,
  toPlotNumber,
  UNAVAILABLE,
} from "../charts/charts-format";
import { scaleOf } from "../hills/hills";
import { closingDay } from "../investments/closing-day";
import type { ManualAccountType } from "../manual-accounts/manual-accounts.types";
import { BigAmount } from "../overview/tile";
import {
  amountDirection,
  categoryLabel,
  formatTransactionAmount,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
// Copied from the demo, so that this page needs no API.
// tests/finance/postgres_homepage_browser.py fails when the demo's data moves on.
import excerpts from "./excerpts.json";
import { NetWorthHills } from "./net-worth-hills";

function Excerpt({
  href,
  title,
  about,
  picture,
  children,
}: {
  href: string;
  title: string;
  about: string;
  /** Spans the bottom of the card, which then has the same sky. */
  picture?: ReactNode;
  children: ReactNode;
}) {
  return (
    <article
      className={`relative flex min-w-0 flex-col overflow-hidden rounded-[1.75rem] wrap-break-word text-ink has-[a:focus-visible]:outline-2 has-[a:focus-visible]:outline-offset-2 has-[a:focus-visible]:outline-white ${picture ? "bg-mint" : "bg-white"}`}
    >
      <div className="flex grow flex-col gap-5 p-5 sm:p-7">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h3 className="text-xl font-bold tracking-tight">
              {/* The link covers the whole card with its picture, and its name stays short. */}
              <Link
                href={href}
                prefetch={false}
                className="outline-none after:absolute after:inset-0 after:z-10 after:rounded-[1.75rem]"
              >
                {title}
              </Link>
            </h3>
            <p className={`mt-1 text-sm ${picture ? "" : "text-muted"}`}>
              {about}
            </p>
          </div>
          <ArrowRight
            size={20}
            aria-hidden
            className="mt-1 shrink-0 text-action"
          />
        </div>
        {children}
      </div>
      {picture}
    </article>
  );
}

function Row({
  icon,
  name,
  detail,
  value,
  note,
}: {
  icon: ReactNode;
  name: string;
  detail: string;
  value: ReactNode;
  note?: string;
}) {
  return (
    <li className="flex min-h-15 flex-wrap items-center gap-3 py-1.5">
      {icon}
      <div className="flex min-w-0 grow basis-40 flex-wrap items-center justify-between gap-x-3">
        <div className="min-w-0 grow basis-24">
          <p className="font-semibold">{name}</p>
          <p className="text-sm text-muted">{detail}</p>
        </div>
        <div className="ml-auto min-w-0 text-right wrap-anywhere">
          <p className="font-semibold">{value}</p>
          {note && <p className="text-sm text-muted">{note}</p>}
        </div>
      </div>
    </li>
  );
}

function OverviewExcerpt({ demo }: { demo: string }) {
  const { net_worth, day, coverage, history } = excerpts.overview;
  const scale = scaleOf(history.map(({ amount }) => toPlotNumber(amount)));
  return (
    <Excerpt
      href={demo + "/overview"}
      title="Overview"
      about="What you have, minus what you owe"
      picture={<NetWorthHills history={history} scale={scale} />}
    >
      <div>
        <p>
          <BigAmount amount={net_worth} className="text-5xl sm:text-6xl" />
        </p>
        <p className="mt-3">
          As of {date(day)}
          {scale &&
            scale.low !== 0 &&
            `. The hills start at ${axisFormatter([scale.low, scale.high], "USD", "en-US")(scale.low)}, not zero.`}
        </p>
        <p>
          {coverage.included < coverage.total && "Partial: "}
          {coverage.included} of {coverage.total} accounts included
        </p>
      </div>
    </Excerpt>
  );
}

type Transaction = (typeof excerpts.transactions)[number];

function detail({
  merchant,
  posted_on,
  status,
  provider_category,
}: Transaction) {
  const label =
    status === "pending"
      ? "Pending"
      : categoryLabel(provider_category, categories);
  // A card payment is both the name and the category.
  return [date(posted_on), label === merchant ? "" : label]
    .filter(Boolean)
    .join(" · ");
}

function Amount({ amount, currency }: Transaction) {
  // As in the app's own list, because a sign is easy to miss by ear.
  return (
    <>
      <span className="sr-only">
        {amountDirection(amount) === "in" ? "Money in " : "Money out "}
      </span>
      {formatTransactionAmount(amount, currency) ?? UNAVAILABLE}
    </>
  );
}

function TransactionsExcerpt({ demo }: { demo: string }) {
  return (
    <Excerpt
      href={demo + "/transactions"}
      title="Transactions"
      about="Every charge, and what counts"
    >
      <ul className="mt-auto">
        {excerpts.transactions.map((item) => (
          <Row
            key={item.id}
            icon={<CategoryIcon category={item.provider_category} />}
            name={item.merchant}
            detail={detail(item)}
            value={<Amount {...item} />}
            note={item.exclusion ? "Not counted" : undefined}
          />
        ))}
      </ul>
    </Excerpt>
  );
}

function AccountsExcerpt({ demo }: { demo: string }) {
  return (
    <Excerpt
      href={demo + "/accounts"}
      title="Accounts"
      about="Each balance, with its date"
    >
      <ul className="mt-auto">
        {excerpts.accounts.map(({ id, name, kind, balance }) => (
          <Row
            key={id}
            icon={<AccountIcon kind={kind as ManualAccountType} />}
            name={name}
            detail={`${balance.amount === null ? "Unknown on" : "As of"} ${date(balance.as_of)}`}
            value={balanceLabel(kind as ManualAccountType, balance)}
          />
        ))}
      </ul>
    </Excerpt>
  );
}

const percent = new Intl.NumberFormat("en-US", {
  style: "percent",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});
const FILLS = ["bg-action", "bg-series-primary", "bg-muted"];

function InvestmentsExcerpt({ demo }: { demo: string }) {
  const { account_value, holdings } = excerpts.investments;
  const { as_of, positions, cash } = holdings;
  const covered = coverageOfAccount(
    [cash.amount, ...positions.map(({ value }) => value?.amount ?? null)],
    account_value.amount,
    "en-US",
  );
  const parts = [
    ...positions.filter(({ share }) => share !== null),
    { name: "Cash", share: cash.share },
    ...positions.filter(({ share }) => share === null),
  ];
  return (
    <Excerpt
      href={demo + "/investments"}
      title="Investments"
      about="What you hold, and how it splits"
    >
      <ul className="mt-auto space-y-4">
        {parts.map(({ name, share }, index) => (
          <li key={name}>
            <p className="flex flex-wrap justify-between gap-x-4">
              <span>{name}</span>
              <span className="font-medium">
                {share === null ? UNAVAILABLE : percent.format(Number(share))}
              </span>
            </p>
            {share !== null && (
              <div
                aria-hidden
                className="mt-1.5 h-2 overflow-hidden rounded-full bg-soft"
              >
                <div
                  className={`h-full rounded-full ${FILLS[index % FILLS.length]}`}
                  style={{ width: `${Number(share) * 100}%` }}
                />
              </div>
            )}
          </li>
        ))}
      </ul>
      <p className="text-sm text-muted">
        Positions and cash as of {date(closingDay(as_of))}. Valued holdings
        cover {covered} of the reported account value.
      </p>
    </Excerpt>
  );
}

export function Excerpts({ demo }: { demo: string }) {
  return (
    <div className="mt-10 grid gap-4 lg:grid-cols-[22rem_minmax(0,1fr)_22rem]">
      <div className="grid lg:col-span-2">
        <OverviewExcerpt demo={demo} />
      </div>
      <TransactionsExcerpt demo={demo} />
      <AccountsExcerpt demo={demo} />
      <div className="grid lg:col-span-2">
        <InvestmentsExcerpt demo={demo} />
      </div>
    </div>
  );
}
