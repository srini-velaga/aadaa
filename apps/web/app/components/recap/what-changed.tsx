import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { useCategories } from "../category-list";
import {
  magnitude,
  periodName,
  type Recap,
  type Target,
} from "../cash-flow-view/model";
import { money, signed } from "../overview/format";
import {
  amountDirection,
  categoryLabel,
} from "../transactions/transactions.format";

type Change = NonNullable<Recap["change"]>;
type Headline = NonNullable<Change["parts"]>["headlines"][number];
type Categories = ReturnType<typeof useCategories>;

const change = (amount: string) => signed(amount, money(amount));
/** Without a sign, zero would read as an amount. */
const moved = (name: string, amount: string) =>
  `${name} ${amountDirection(amount) === "none" ? "unchanged" : change(amount)}`;
const isMore = (amount: string) => amountDirection(amount) === "in";

function because(party: Headline["party"]) {
  if (!party) return null;
  const { name, change: own, rest, alone } = party;
  if (alone) return `${name} accounted for all of it.`;
  const others = amountDirection(rest);
  if (others === "none")
    return `${name} accounted for ${money(magnitude(own))}.`;
  return others === amountDirection(own)
    ? `${name} accounted for ${money(magnitude(own))}. The other ${money(magnitude(rest))} came from others.`
    : `${name} ${change(own)}, others ${change(rest)}.`;
}

/** Only what the figures say, never why. */
export function sentence(
  { part, category, change: amount }: Headline,
  recap: Recap,
  before: Recap,
  categories: Categories,
) {
  // Exact, though without the cents where there are none.
  const size = money(magnitude(amount)).replace(/\.00$/, "");
  const over = [recap, before].some(
    ({ kept }) => kept !== null && amountDirection(kept) === "out",
  );
  if (part === "kept" && !over)
    return `You kept ${size} ${isMore(amount) ? "more" : "less"}`;
  const name =
    part === "kept"
      ? // Nothing was kept in a month that cost more than it brought in.
        "Cash flow"
      : part === "income"
        ? "Income"
        : category
          ? categoryLabel(category, categories)
          : "Uncategorized spending";
  return `${name} ${isMore(amount) ? "rose" : "fell"} by ${size}`;
}

/** A line that opens in place. */
export function Expandable({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <details className="group">
      <summary className="-mx-2 flex min-h-12 cursor-pointer list-none items-center justify-between gap-2 rounded-xl px-2 py-2 font-semibold hover:bg-page focus-visible:outline-2 focus-visible:outline-ink [&::-webkit-details-marker]:hidden">
        {label}
        <ChevronRight
          aria-hidden
          size={18}
          className="shrink-0 text-muted transition-transform group-open:rotate-90 motion-reduce:transition-none"
        />
      </summary>
      <div className="pb-3 text-sm leading-6 text-muted">{children}</div>
    </details>
  );
}

/** The largest changes from the month before, each with what is behind it. */
export function WhatChanged({
  recap,
  before,
  show,
}: {
  recap: Recap;
  before: Recap;
  show: (target: Target, focus: () => void) => void;
}) {
  const categories = useCategories();
  const { change: changes, month } = recap;
  // An older API has no parts.
  if (!changes?.parts) return null;
  const { headlines, threshold, sources } = changes.parts;
  if (!headlines.length)
    return (
      <p className="mt-2 text-sm leading-6 text-muted">
        No single change of {money(threshold)} or more.
      </p>
    );
  return (
    <ul className="mt-1 divide-y divide-ink/10">
      {headlines.map((headline) => {
        const { part, category, party } = headline;
        const evidence = because(party);
        return (
          <li key={part + category}>
            <Expandable label={sentence(headline, recap, before, categories)}>
              {part === "kept" && (
                <p>
                  {moved("Income", changes.income)},{" "}
                  {moved("spending", changes.spending)}.
                </p>
              )}
              {evidence && <p>{evidence}</p>}
              {part === "income" && sources.length > 0 && (
                <dl className="mt-1 space-y-1">
                  {sources.map(({ name, amount, before: was }, i) => (
                    <div key={i} className="flex flex-wrap gap-x-3">
                      <dt className="grow text-ink">{name ?? "No name"}</dt>
                      <dd className="tabular-nums">
                        <span>
                          {periodName(before.month, true)} {money(was)}
                        </span>{" "}
                        ·{" "}
                        <span>
                          {periodName(month, true)} {money(amount)}
                        </span>
                      </dd>
                    </div>
                  ))}
                </dl>
              )}
              {part === "spending" && (
                <button
                  type="button"
                  aria-haspopup="dialog"
                  className="min-h-11 font-semibold text-action focus-visible:outline-2 focus-visible:outline-ink"
                  onClick={({ currentTarget }) =>
                    show(
                      {
                        period: month,
                        selected: month,
                        category: category ?? "uncategorized",
                        compare: true,
                      },
                      () => currentTarget.focus(),
                    )
                  }
                >
                  See both months
                </button>
              )}
            </Expandable>
          </li>
        );
      })}
    </ul>
  );
}
