import { ArrowRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { categories } from "../../(shell)/transactions/filters";
import { AccountIcon } from "../account-icon";
import { balanceLabel } from "../accounts/balance-label";
import { categoryColor, CategoryIcon, fills } from "../category";
import { addAmounts, toPlotNumber } from "../charts/charts-format";
import type { ManualAccountType } from "../manual-accounts/manual-accounts.types";
import { periodName } from "../cash-flow-view/model";
import { money } from "../overview/format";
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

/** How many categories have a bar of their own. */
const NAMED = 4;

function Excerpt({
  href,
  page,
  question,
  children,
}: {
  href: string;
  page: string;
  question: string;
  children: ReactNode;
}) {
  return (
    <article className="relative flex min-w-0 flex-col gap-5 overflow-hidden rounded-[1.75rem] bg-white p-5 wrap-break-word text-ink has-[a:focus-visible]:outline-2 has-[a:focus-visible]:outline-offset-2 has-[a:focus-visible]:outline-white sm:p-7">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm text-muted">{page}</p>
          <h3 className="text-xl font-bold tracking-tight">
            {/* The link covers the whole card, and its name stays short. */}
            <Link
              href={href}
              prefetch={false}
              className="outline-none after:absolute after:inset-0 after:z-10 after:rounded-[1.75rem]"
            >
              {question}
            </Link>
          </h3>
        </div>
        <ArrowRight
          size={20}
          aria-hidden
          className="mt-1 shrink-0 text-action"
        />
      </div>
      {children}
    </article>
  );
}

/** The figure of a card, what it is, and how much of the money it covers. */
function Figure({
  amount,
  about,
  coverage: { included, total },
}: {
  amount: string;
  about: string;
  coverage: { included: number; total: number };
}) {
  return (
    <div>
      <p>
        <BigAmount amount={amount} className="text-4xl" />
      </p>
      <p className="mt-2 text-sm">{about}</p>
      <p className="text-sm text-muted">
        {included < total && "Partial: "}
        {included} of {total} accounts included
      </p>
    </div>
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
  detail?: string;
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
          {detail && <p className="text-sm text-muted">{detail}</p>}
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
  const { net_worth, day, coverage } = excerpts.overview;
  return (
    <Excerpt
      href={demo + "/overview"}
      page="Overview"
      question="What do I own?"
    >
      <Figure
        amount={net_worth}
        about={`Net worth, as of ${date(day)}`}
        coverage={coverage}
      />
      <ul className="mt-auto">
        {excerpts.accounts.map(({ id, name, kind, balance }) => (
          <Row
            key={id}
            icon={<AccountIcon kind={kind as ManualAccountType} />}
            name={name}
            value={balanceLabel(kind as ManualAccountType, balance)}
          />
        ))}
      </ul>
    </Excerpt>
  );
}

function TrendsExcerpt({ demo }: { demo: string }) {
  const { total, coverage, months, categories: spent } = excerpts.trends;
  const [{ period, partial }] = months;
  const rest = spent.slice(NAMED);
  const whole = toPlotNumber(total.spending) ?? 0;
  const rows = [
    ...spent.slice(0, NAMED).map(({ category, amount }) => ({
      key: category,
      name: categoryLabel(category, categories),
      amount,
    })),
    {
      key: "more",
      name: `${rest.length} more`,
      amount: addAmounts(rest.map(({ amount }) => amount)),
    },
  ];
  return (
    <Excerpt href={demo + "/trends"} page="Trends" question="Where did it go?">
      <Figure
        amount={total.spending}
        about={`Spent in ${periodName(period)}${partial ? " (partial)" : ""}`}
        coverage={coverage}
      />
      <ul className="mt-auto space-y-3 pb-1">
        {rows.map(({ key, name, amount }) => (
          <li key={key}>
            <p className="flex flex-wrap justify-between gap-x-3 font-semibold">
              <span>{name}</span>
              <span className="ml-auto tabular-nums">{money(amount)}</span>
            </p>
            <p aria-hidden className="mt-1 h-2 rounded-full bg-page">
              <span
                className={`block h-full min-w-px rounded-full ${fills[categoryColor(key)]}`}
                style={{
                  width: `${(100 * (toPlotNumber(amount) ?? 0)) / whole}%`,
                }}
              />
            </p>
          </li>
        ))}
      </ul>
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
  const kind = exclusion.kind as TransactionExclusion["kind"];
  const counterpartAccountId = exclusion.counterpart_account_id;
  return transactionSign(
    {
      ...item,
      accountId: item.account_id,
      providerCategory: item.provider_category,
      ruleCategory: null,
      categoryOverride: null,
      exclusion: { kind, counterpartAccountId },
    },
    excerpts.accounts,
    categories,
    // Transactions shows both sides of a move as one row.
    counterpartAccountId ? { accountId: counterpartAccountId } : undefined,
  );
}

function TransactionsExcerpt({ demo }: { demo: string }) {
  return (
    <Excerpt
      href={demo + "/transactions"}
      page="Transactions"
      question="What was that charge?"
    >
      <ul className="my-auto">
        {excerpts.transactions.map((item) => (
          <Row
            key={item.id}
            icon={<CategoryIcon category={item.provider_category} />}
            name={item.merchant}
            detail={detail(item)}
            value={
              <TransactionAmount
                transaction={item}
                moved={!!item.exclusion?.counterpart_account_id}
              />
            }
            sign={excerptSign(item)}
          />
        ))}
      </ul>
    </Excerpt>
  );
}

export function Excerpts({ demo }: { demo: string }) {
  return (
    <div className="mt-6 grid gap-4 lg:grid-cols-3">
      <OverviewExcerpt demo={demo} />
      <TrendsExcerpt demo={demo} />
      <TransactionsExcerpt demo={demo} />
    </div>
  );
}
