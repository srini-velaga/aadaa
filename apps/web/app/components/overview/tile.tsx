import { ChevronRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { BAR_CLASS, Placeholder, UNSEEN_CLASS } from "../placeholder";
import { money } from "./format";

export const linkClass =
  "text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

/** An amount with its cents at half the size. */
export function BigAmount({
  amount,
  currency,
  className,
}: {
  amount: string | null;
  currency?: string;
  className: string;
}) {
  const text = money(amount, currency);
  const cents = text.lastIndexOf(".");
  return (
    <span
      className={`figure ${className} leading-none font-extrabold tracking-tight tabular-nums`}
    >
      {cents < 0 ? text : text.slice(0, cents)}
      {cents >= 0 && <span className="text-[0.5em]">{text.slice(cents)}</span>}
    </span>
  );
}

/** The figure of a scene, in a container. Undefined keeps its place while loading. */
export function SceneAmount({
  amount,
  currency,
}: {
  amount?: string | null;
  currency?: string;
}) {
  return (
    <p className="mt-1 flex min-h-[min(14cqi,5.25rem)] items-end">
      {amount === undefined ? (
        <span
          aria-hidden="true"
          className={`mb-[0.1em] h-[min(10cqi,3.75rem)] w-3/5 max-w-72 ${BAR_CLASS}`}
        />
      ) : (
        <BigAmount
          amount={amount}
          currency={currency}
          // Long amounts are smaller, so that they stay on one line.
          className={
            money(amount, currency).length > 14
              ? "text-[min(7cqi,3.5rem)]"
              : "text-[min(14cqi,5.25rem)]"
          }
        />
      )}
    </p>
  );
}

const shape = "min-w-0 rounded-[1.75rem] p-5 sm:p-7";
/** About as tall as with figures, so that a tile that loads or fails moves no other. */
const heights: Record<string, string> = {
  Accounts: "min-h-64",
  "This month": "min-h-56",
  "Recent activity": "min-h-64",
  Spending: "min-h-152 sm:min-h-104",
  Estimate: "min-h-80",
  Upcoming: "min-h-52",
  "Cash flow": "min-h-152",
  Categories: "min-h-140 sm:min-h-83 lg:min-h-65",
};

/** One tile below the hills. */
export function Tile({
  name,
  size = name,
  note,
  sum,
  action,
  link,
  ink = false,
  children,
}: {
  name: string;
  /** The tile whose height it has, where its name changes. */
  size?: string;
  /** The dates that it covers. */
  note?: ReactNode;
  /** A sum of what it lists. */
  sum?: string | null;
  action?: ReactNode;
  link?: { href: string; label: string; onNavigate?: () => void };
  /** At most one on a page. Everything in it changes to its colors for ink. */
  ink?: boolean;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={name}
      data-tile={size}
      className={`${shape} ${heights[size] ?? ""} ${ink ? "ink-tile" : "bg-white"}`}
    >
      <div className={`flex h-full flex-col ${ink ? "on-ink" : ""}`}>
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-3">
          <h2 className="text-xl font-bold tracking-tight">{name}</h2>
          {action}
          {sum && <p className="text-sm text-muted">{sum}</p>}
          {link && (
            <Link
              href={link.href}
              onNavigate={link.onNavigate}
              className={
                linkClass +
                " -my-3 inline-flex min-h-11 items-center text-sm font-medium"
              }
            >
              {link.label}
            </Link>
          )}
        </div>
        {note && <p className="text-sm leading-6 text-muted">{note}</p>}
        {children}
      </div>
    </section>
  );
}

/** The title stays, so that everyone sees which part of the page is missing. */
export function FailedTile({
  name,
  children,
}: {
  name: string;
  children: ReactNode;
}) {
  return (
    <Tile name={name}>
      <div className="mt-3 *:bg-transparent *:p-0">{children}</div>
    </Tile>
  );
}

/** Route fallbacks show the same tile. Only the page announces it. */
export function LoadingTile({
  name,
  ink,
  announce = true,
}: {
  name: string;
  ink?: boolean;
  announce?: boolean;
}) {
  return (
    <Tile name={name} ink={ink}>
      <p className={UNSEEN_CLASS} role={announce ? "status" : undefined}>
        Loading {name.toLowerCase()}…
      </p>
      <Placeholder />
    </Tile>
  );
}

/** Goes on a list of rows, which leave out their pictures where text is very large. */
export const rowsClass = "@container wrap-anywhere tabular-nums";
const picture = "shrink-0 @max-[12rem]:hidden";

/** One line of a tile. The amount goes below the name where there is no room for both. */
export function RowContent({
  icon,
  name,
  about,
  amount,
  tone = "",
  arrow = false,
}: {
  icon: ReactNode;
  name: ReactNode;
  about: string;
  amount: ReactNode;
  /** The color of the amount. */
  tone?: string;
  /** Whether it leads somewhere. */
  arrow?: boolean;
}) {
  return (
    <>
      <span className={picture}>{icon}</span>
      <span className="flex min-w-0 grow flex-wrap items-center justify-between gap-x-3">
        <span className="min-w-0 grow basis-24">
          <span className="block font-semibold">{name}</span>
          <span className="block text-sm leading-5 text-muted">{about}</span>
        </span>
        <span className={`ml-auto text-right font-bold ${tone}`}>{amount}</span>
      </span>
      {arrow && (
        <ChevronRight
          aria-hidden
          size={18}
          className={`text-muted ${picture}`}
        />
      )}
    </>
  );
}
