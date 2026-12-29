"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { components } from "@finance/api-client";
import { dayLabel, periodName } from "../cash-flow-view/model";
import { CategoryIcon } from "../category";
import { useCategories } from "../category-list";
import { addAmounts } from "../charts/charts-format";
import {
  amountDirection,
  categoryLabel,
  countTransactions,
} from "../transactions/transactions.format";
import { SECONDARY_BUTTON_CLASS } from "../transactions/transactions.styles";
import { exactMoney, money } from "./format";
import { merchant, paymentLink, type OpenPayment } from "./payments";

type Schema = components["schemas"];
type Expected = NonNullable<Schema["Ahead"]["expected"]>;
type Month = Schema["HistoryMonth"];
export type LoadMonth = (
  month: string,
) => Promise<Schema["MonthPurchases"] | null>;

const negate = (a: string) => (a.startsWith("-") ? a.slice(1) : "-" + a);
const equal = (a: string, b: string) =>
  amountDirection(addAmounts([a, negate(b)])) === "none";

/** Whether the typical month is what its middle month or months make it. */
function typical(other: string, months: Month[]) {
  const middle = months.filter((m) => m.middle).map((m) => m.amount);
  if (middle.length === 1) middle.push(middle[0]);
  if (middle.length !== 2) return false;
  const sum = addAmounts(middle);
  if (amountDirection(sum) !== "in") return equal(other, "0");
  // Halfway between two amounts is rounded to a whole cent.
  return Math.abs(Number(addAmounts([other, other, negate(sum)]))) < 0.011;
}

/**
 * What the two parts are made of. Null when the API doesn't send it yet, or when it
 * doesn't add up to the estimate.
 */
export function explained(expected: Expected) {
  // An older API sends neither.
  const due: Expected["due"] | undefined = expected.due;
  const months: Month[] | undefined = expected.months;
  if (!due || !months) return null;
  const adds =
    equal(addAmounts(due.map((d) => d.amount)), expected.recurring) &&
    equal(addAmounts([expected.recurring, expected.other]), expected.total) &&
    months.every((m) =>
      equal(addAmounts(m.categories.map((c) => c.amount)), m.amount),
    ) &&
    typical(expected.other, months);
  return adds ? { due, months } : null;
}

function Sheet({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (ref.current && !ref.current.open) ref.current.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      onClose={close}
      // The panel covers the dialog, so only the backdrop is the dialog itself.
      onClick={(event) => {
        if (event.target === event.currentTarget) event.currentTarget.close();
      }}
      className="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-none overflow-y-auto overscroll-contain bg-ivory p-0 text-ink [overflow-wrap:anywhere] backdrop:bg-ink/40 sm:max-w-md"
    >
      <div className="min-h-full pt-[max(1.25rem,env(safe-area-inset-top))] pr-[max(1.25rem,env(safe-area-inset-right))] pb-[max(1.25rem,env(safe-area-inset-bottom))] pl-[max(1.25rem,env(safe-area-inset-left))] sm:p-7">
        <div className="flex items-start justify-between gap-4">
          <h2 id={id} className="min-w-0 text-2xl font-semibold tracking-tight">
            {title}
          </h2>
          <button
            type="button"
            aria-label="Close"
            onClick={() => ref.current?.close()}
            className={`${SECONDARY_BUTTON_CLASS} w-11 shrink-0 px-0`}
          >
            <X size={18} aria-hidden />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}

export function DueSheet({
  month,
  total,
  due,
  open,
  close,
}: {
  month: string;
  total: string;
  due: Expected["due"];
  open?: OpenPayment;
  close: () => void;
}) {
  const categories = useCategories();
  return (
    <Sheet title={"Due in " + periodName(month, true)} close={close}>
      <p className="mt-3 text-3xl font-medium tracking-tight tabular-nums">
        {money(total)}
      </p>
      <ul className="mt-4 divide-y divide-alert-middle">
        {due.map((payment) => (
          <li key={payment.id + payment.due_on}>
            <Link
              {...paymentLink(payment.id, open)}
              className="flex min-h-14 items-center gap-3 rounded-lg py-2 hover:bg-soft focus-visible:outline-2"
            >
              <CategoryIcon
                category={payment.category}
                categories={categories}
              />
              <span className="min-w-0 flex-1">
                <span className="block font-semibold">
                  {merchant(payment.name)}
                </span>
                <span className="block text-sm text-muted">
                  {dayLabel(payment.due_on)}
                </span>
              </span>
              <span className="font-bold tabular-nums">
                {payment.varies && "about "}
                {money(payment.amount)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Sheet>
  );
}

/** Loaded when asked for, and checked against the month's amount before it shows. */
function Purchases({ month, load }: { month: Month; load: LoadMonth }) {
  const [state, setState] = useState<
    "closed" | "loading" | "failed" | "changed" | Schema["LedgerRow"][]
  >("closed");
  async function read() {
    setState("loading");
    const answer = await load(month.month).catch(() => null);
    if (!answer) return setState("failed");
    const spent = negate(addAmounts(answer.transactions.map((t) => t.amount)));
    setState(equal(spent, month.amount) ? answer.transactions : "changed");
  }
  if (typeof state === "string")
    return (
      <div className="mt-2">
        {state === "failed" && (
          <p role="alert" className="text-sm">
            Couldn’t load these transactions.
          </p>
        )}
        {state === "changed" ? (
          <p role="alert" className="text-sm">
            These changed since the estimate. Reload the page.
          </p>
        ) : (
          <button
            type="button"
            aria-busy={state === "loading"}
            onClick={() => state !== "loading" && void read()}
            className={SECONDARY_BUTTON_CLASS}
          >
            {state === "loading"
              ? "Loading…"
              : state === "failed"
                ? "Try again"
                : "See " + countTransactions(month.transactions)}
          </button>
        )}
      </div>
    );
  return (
    <ul className="mt-2 text-sm">
      {state.map((row) => (
        <li key={row.id} className="flex justify-between gap-3 py-1.5">
          <span className="min-w-0">
            <span className="text-muted">{dayLabel(row.posted_on)}</span>{" "}
            {merchant(row.merchant ?? "")}
          </span>
          {/* A purchase reads as what it cost, and a refund as less than nothing. */}
          <span className="tabular-nums">{exactMoney(negate(row.amount))}</span>
        </li>
      ))}
    </ul>
  );
}

export function OtherSheet({
  other,
  months,
  load,
  close,
}: {
  other: string;
  months: Month[];
  load: LoadMonth;
  close: () => void;
}) {
  const categories = useCategories();
  const middle = months.filter((m) => m.middle);
  const belowZero = middle.some((m) => m.amount.startsWith("-"));
  return (
    <Sheet title="Other spending" close={close}>
      <p className="mt-3 text-3xl font-medium tracking-tight tabular-nums">
        {money(other)}
      </p>
      <p className="mt-2 text-sm text-muted">
        {months.length % 2
          ? "The middle one"
          : "Halfway between the middle two"}{" "}
        of your last {months.length} full months, without recurring payments.
        This is past spending, not a list of what is coming.
        {belowZero && " It never counts below $0."}
      </p>
      <ul className="mt-4 space-y-1">
        {months.map((month) => (
          <li key={month.month}>
            <details
              className={"rounded-2xl px-3 " + (month.middle ? "bg-soft" : "")}
            >
              <summary className="flex min-h-12 cursor-pointer flex-wrap items-center justify-between gap-x-3 focus-visible:outline-2">
                <span>
                  <span className="font-semibold">
                    {periodName(month.month)}
                  </span>
                  {month.middle && (
                    <span className="ml-2 text-sm text-muted">Middle</span>
                  )}
                </span>
                <span className="ml-auto font-bold tabular-nums">
                  {money(month.amount)}
                </span>
              </summary>
              <div className="pb-3">
                <ul className="text-sm">
                  {month.categories.map(({ category, amount }) => (
                    <li
                      key={category ?? ""}
                      className="flex justify-between gap-3 py-1"
                    >
                      <span>{categoryLabel(category, categories)}</span>
                      <span className="tabular-nums">{money(amount)}</span>
                    </li>
                  ))}
                </ul>
                {month.transactions > 0 && (
                  <Purchases month={month} load={load} />
                )}
              </div>
            </details>
          </li>
        ))}
      </ul>
    </Sheet>
  );
}
