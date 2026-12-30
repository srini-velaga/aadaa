import { ChevronRight } from "lucide-react";
import { useCategories } from "../category-list";
import { magnitude, periodName, type Target } from "../cash-flow-view/model";
import { money, signed } from "../overview/format";
import {
  amountDirection,
  categoryLabel,
} from "../transactions/transactions.format";
import type { Recap } from "./recap";

type Change = NonNullable<Recap["change"]>;
type Parts = NonNullable<Change["parts"]>;
type Headline = Parts["headlines"][number];
type Party = Headline["party"];
type Categories = ReturnType<typeof useCategories>;

const change = (amount: string) => signed(amount, money(amount));
/** Without a sign, zero would read as an amount. */
const moved = (name: string, amount: string) =>
  `${name} ${amountDirection(amount) === "none" ? "unchanged" : change(amount)}`;
const isMore = (amount: string) => amountDirection(amount) === "in";

/** The name and what is left, so that the two add up to the whole change. */
export function both({ name, change: own, rest }: NonNullable<Party>) {
  return `${name} ${change(own)}, others ${change(rest)}`;
}

function because(party: Party) {
  if (!party) return null;
  const { name, change: own, rest, alone } = party;
  const others = amountDirection(rest);
  if (alone) return `${name} accounted for all of it`;
  return others === amountDirection(own) || others === "none"
    ? `${name} accounted for ${money(magnitude(own))}`
    : both(party);
}

/** Only what the figures say, never why. */
export function sentence(
  { part, category, change: amount }: Headline,
  recap: Recap,
  before: Recap,
  categories: Categories,
) {
  const size = money(magnitude(amount));
  if (part !== "kept") {
    const name =
      part === "income"
        ? "Income"
        : category
          ? categoryLabel(category, categories)
          : "Uncategorized spending";
    return `${name} ${isMore(amount) ? "rose" : "fell"} ${size}`;
  }
  const overspent = [recap, before].filter(
    ({ kept }) => kept !== null && amountDirection(kept) === "out",
  ).length;
  // In a month that cost more than it brought in, nothing was kept.
  if (overspent === 2)
    return `You overspent ${size} ${isMore(amount) ? "less" : "more"}`;
  const more = isMore(amount) ? "more" : "less";
  return overspent
    ? `${size} ${more} was left over`
    : `You kept ${size} ${more}`;
}

/** The largest changes from the month before, each with what is behind it. */
export function WhatChanged({
  recap,
  before,
  show,
  openDetails,
}: {
  recap: Recap;
  before: Recap;
  show: (target: Target, focus: () => void) => void;
  /** Both months side by side, with everyone who paid. */
  openDetails: () => void;
}) {
  const categories = useCategories();
  const { change: changes, month } = recap;
  // An older API has no parts.
  if (!changes?.parts) return null;
  const { headlines, threshold } = changes.parts;
  return (
    <section aria-label="What changed" className="mt-6">
      <h3 className="text-lg font-bold tracking-tight">What changed</h3>
      {!headlines.length && (
        <p className="mt-2 text-sm leading-6 text-muted">
          No single change of {money(threshold)} or more from{" "}
          {periodName(before.month, true)}.
        </p>
      )}
      <ul className="mt-1 divide-y divide-ink/10">
        {headlines.map((headline) => {
          const { part, category } = headline;
          const note =
            part === "kept"
              ? `${moved("Income", changes.income)}, ${moved("spending", changes.spending)}`
              : because(headline.party);
          return (
            <li key={part + category}>
              <button
                aria-haspopup={part === "spending" ? "dialog" : undefined}
                className="flex min-h-14 w-full items-center gap-2 rounded-xl py-2 text-left hover:bg-page focus-visible:outline-2 focus-visible:outline-ink"
                onClick={({ currentTarget }) =>
                  part === "spending"
                    ? show(
                        {
                          period: month,
                          selected: month,
                          category: category ?? "uncategorized",
                          compare: true,
                        },
                        () => currentTarget.focus(),
                      )
                    : openDetails()
                }
              >
                <span className="flex min-w-0 grow flex-wrap items-baseline justify-between gap-x-3">
                  <span className="font-semibold">
                    {sentence(headline, recap, before, categories)}
                  </span>
                  <span className="text-sm font-semibold text-action max-sm:order-1">
                    {part === "spending" ? "See both months" : "See breakdown"}
                  </span>
                  {note && (
                    <span className="basis-full text-sm text-muted">
                      {note}
                    </span>
                  )}
                </span>
                <ChevronRight
                  aria-hidden
                  size={18}
                  className="shrink-0 text-muted"
                />
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
