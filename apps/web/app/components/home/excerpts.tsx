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
} from "../charts/charts-format";
import { FieldPicture } from "../fields/field-picture";
import { scaleOf } from "../hills/hills";
import { closingDay } from "../investments/closing-day";
import type { InvestmentsData } from "../investments/investments.types";
import { readHoldings } from "../investments/parts";
import type { ManualAccountType } from "../manual-accounts/manual-accounts.types";
import { BigAmount } from "../overview/tile";
import {
  categoryLabel,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import {
  transactionSign,
  TransactionSign,
  TransactionAmount,
} from "../transactions/transaction-sign";
import type { TransactionExclusion } from "../transactions/transactions.types";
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
  sign,
}: {
  icon: ReactNode;
  name: string;
  detail: string;
  value: ReactNode;
  sign?: ReturnType<typeof transactionSign>;
}) {
  return (
    <li className="flex min-h-15 flex-wrap items-center gap-3 py-1.5">
      {icon}
      <div className="flex min-w-0 grow basis-40 flex-wrap items-center justify-between gap-x-3">
        <div className="min-w-0 grow basis-24">
          <p className={sign ? "font-semibold text-muted" : "font-semibold"}>
            {name}
          </p>
          <p className="text-sm text-muted">{detail}</p>
          {sign && <TransactionSign sign={sign} />}
        </div>
        <div className="ml-auto min-w-0 text-right wrap-anywhere">
          <p className={sign ? "font-normal text-muted" : "font-semibold"}>
            {value}
          </p>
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
    status === "pending" ? "" : categoryLabel(provider_category, categories);
  // A card payment is both the name and the category.
  return [date(posted_on), label === merchant ? "" : label]
    .filter(Boolean)
    .join(" · ");
}

function excerptSign(item: Transaction) {
  const { exclusion } = item;
  if (!exclusion) return null;
  return transactionSign(
    {
      ...item,
      providerCategory: item.provider_category,
      ruleCategory: null,
      categoryOverride: null,
      exclusion: {
        kind: exclusion.kind as TransactionExclusion["kind"],
        counterpartAccountId: exclusion.counterpart_account_id,
      },
    },
    excerpts.accounts,
    categories,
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
            value={<TransactionAmount transaction={item} />}
            sign={excerptSign(item)}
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

const list = new Intl.ListFormat("en-US");

function InvestmentsExcerpt({ demo }: { demo: string }) {
  const { currency, account_value, holdings: snapshot } = excerpts.investments;
  const { holdings, fields } = readHoldings({
    currency,
    positions: snapshot.positions as InvestmentsData["positions"],
    cash: snapshot.cash.amount,
  });
  const covered = coverageOfAccount(
    holdings.map(({ amount }) => amount),
    account_value.amount,
    "en-US",
  );
  const unpriced = holdings.filter(({ amount }) => amount === null);
  return (
    <Excerpt
      href={demo + "/investments"}
      title="Investments"
      about="What you hold, and how it splits"
      picture={
        <div
          role="img"
          aria-label={list.format(
            fields.map(({ name, share }) => `${name} ${share}`),
          )}
          className="relative mt-auto h-47.5 sm:h-56"
        >
          <FieldPicture fields={fields} still />
        </div>
      }
    >
      <div>
        <p>
          <BigAmount
            amount={account_value.amount}
            className="text-5xl sm:text-6xl"
          />
        </p>
        <p className="mt-3">
          Reported account value, {date(account_value.as_of)}
        </p>
        <p>
          {covered} of it has a price.{" "}
          {unpriced.length > 0 &&
            `${list.format(unpriced.map(({ name }) => name))} has none, so it is not in the shares.`}
        </p>
        <p>Positions and cash as of {date(closingDay(snapshot.as_of))}.</p>
      </div>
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
