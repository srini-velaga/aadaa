import { ArrowUpRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { categories } from "../../(shell)/transactions/filters";
import { periodName } from "../cash-flow-view/model";
import { money } from "../overview/format";
import {
  categoryLabel,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import { TransactionAmount } from "../transactions/transaction-sign";
// Copied from the demo, so that this page needs no API.
// tests/finance/postgres_homepage_browser.py fails when the demo's data moves on.
import excerpts from "./excerpts.json";

function covered({ included, total }: { included: number; total: number }) {
  return included < total
    ? `Partial: ${included} of ${total} accounts included`
    : `${total} accounts`;
}

function Excerpt({
  href,
  page,
  question,
  figure,
  about,
  context,
}: {
  href: string;
  page: string;
  question: string;
  figure: ReactNode;
  /** What the figure is, and of which day or month. */
  about: string;
  context: string;
}) {
  return (
    <article className="relative flex min-w-0 flex-col gap-1.5 rounded-[1.75rem] bg-on-ink-panel p-5 wrap-break-word transition-colors hover:bg-on-ink-raised has-[a:focus-visible]:outline-2 has-[a:focus-visible]:outline-offset-2 has-[a:focus-visible]:outline-paper sm:p-6 forced-colors:border">
      <p className="flex items-center justify-between gap-3 font-semibold text-on-ink-mint">
        <span className="min-w-0">{page}</span>
        <ArrowUpRight size={18} aria-hidden className="shrink-0" />
      </p>
      <h3 className="text-xl font-bold tracking-tight">
        {/* The link covers the whole card, and its name stays short. */}
        <Link
          href={href}
          prefetch={false}
          className="outline-none after:absolute after:inset-0 after:rounded-[1.75rem]"
        >
          {question}
        </Link>
      </h3>
      <div className="mt-auto pt-2 text-sm text-on-ink-muted md:pt-4">
        <p className="text-2xl font-extrabold tracking-tight text-paper tabular-nums">
          {figure}
        </p>
        <p className="mt-1">{about}</p>
        <p>{context}</p>
      </div>
    </article>
  );
}

export function Excerpts({
  demo,
  saved = excerpts,
}: {
  demo: string;
  saved?: typeof excerpts;
}) {
  const { overview, trends } = saved;
  const [{ period, partial }] = trends.months;
  const [purchase] = saved.transactions;
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <Excerpt
        href={demo + "/overview"}
        page="Overview"
        question="What do I own?"
        figure={money(overview.net_worth)}
        about={`Net worth · ${date(overview.day)}`}
        context={covered(overview.coverage)}
      />
      <Excerpt
        href={demo + "/trends"}
        page="Trends"
        question="Where did it go?"
        figure={money(trends.total.spending)}
        about={`Spent · ${periodName(period)}${partial ? " (partial)" : ""}`}
        context={covered(trends.coverage)}
      />
      <Excerpt
        href={demo + "/transactions"}
        page="Transactions"
        question="What was that charge?"
        figure={<TransactionAmount transaction={purchase} />}
        about={`${purchase.merchant} · ${date(purchase.posted_on)}`}
        context={`${categoryLabel(purchase.provider_category, categories)} · ${purchase.status === "pending" ? "Pending" : "Posted"}`}
      />
    </div>
  );
}
