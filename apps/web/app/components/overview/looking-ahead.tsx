import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import {
  dayLabel,
  magnitude,
  periodName,
  wholeDollars,
  type Target,
} from "../cash-flow-view/model";
import { CategoryIcon } from "../category";
import { useCategories } from "../category-list";
import { addAmounts, toPlotNumber } from "../charts/charts-format";
import { amountDirection } from "../transactions/transactions.format";
import {
  DueSheet,
  explained,
  OtherSheet,
  type LoadMonth,
} from "./expected-detail";
import { money } from "./format";
import {
  merchant,
  paymentLink,
  recurringPath,
  type Forecast,
  type OpenPayment,
  type Recurring,
} from "./payments";
import { Tile } from "./tile";

type Part = { amount: string; color: string; label: string };
function Bar({ parts, small = false }: { parts: Part[]; small?: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={"flex gap-0.5 " + (small ? "mt-2.5 h-2.5" : "mt-5 h-7")}
    >
      {parts.map(({ amount, color, label }) => {
        const size = toPlotNumber(amount) ?? 0;
        return size > 0 ? (
          <span
            key={label}
            className={
              "min-w-1 basis-0 forced-colors:border " +
              (small ? "rounded " : "rounded-md ") +
              color
            }
            style={{ flexGrow: size * 100 }}
          />
        ) : null;
      })}
    </span>
  );
}
// Whole dollars, unless the two parts would then seem not to add up to the total.
function rounded(total: string, parts: string[]) {
  const whole = (amount: string) => wholeDollars(amount).replace(/[$,]/g, "");
  const adds = Number(addAmounts(parts.map(whole))) === Number(whole(total));
  return adds ? wholeDollars : money;
}
function Row({
  color,
  label,
  amount,
  onClick,
}: {
  color: string;
  label: string;
  amount: string;
  onClick?: () => void;
}) {
  const content = (
    <>
      <span className={"size-2.5 shrink-0 rounded-xs " + color} />
      <span className="min-w-0 flex-1 text-sm text-muted">{label}</span>
      <span className="font-bold tabular-nums">{amount}</span>
    </>
  );
  const row = "flex min-h-11 w-full items-center gap-2 text-left";
  return onClick ? (
    <button
      type="button"
      aria-haspopup="dialog"
      className={row + " rounded-lg hover:bg-page focus-visible:outline-2"}
      onClick={onClick}
    >
      {content}
      <ChevronRight aria-hidden size={18} className="shrink-0 text-muted" />
    </button>
  ) : (
    <div className={row}>{content}</div>
  );
}
function Estimate({
  expected,
  ready_in,
  needed_months,
  full_months,
  next_month,
  show,
}: Forecast["ahead"] & { show: (sheet: Sheet) => void }) {
  if (!expected)
    return (
      <>
        <p className="mt-4 text-2xl font-extrabold tracking-tight sm:text-4xl">
          {ready_in
            ? "Ready in " + periodName(ready_in, true)
            : "Not ready yet"}
        </p>
        <div aria-hidden="true" className="mt-5 flex h-7 gap-0.5">
          {Array.from({ length: needed_months }, (_, i) => (
            <span
              key={i}
              className={
                "flex-1 rounded-md " +
                (i < full_months ? "bg-action" : "bg-page")
              }
            />
          ))}
        </div>
        <p className="mt-3 text-sm text-muted">
          {full_months} of {needed_months} full months
        </p>
      </>
    );
  const detail = explained(expected);
  const format = rounded(expected.total, [expected.recurring, expected.other]);
  const none = amountDirection(expected.recurring) === "none";
  const parts = [
    {
      amount: expected.recurring,
      color: "bg-action",
      label: "Recurring payments due",
      sheet: "due" as const,
      shown: !none,
    },
    {
      amount: expected.other,
      color: "bg-stone",
      label: "Other spending · typical month",
      sheet: "other" as const,
      // With its months there is something to open, even when it comes to nothing.
      shown: detail !== null || amountDirection(expected.other) !== "none",
    },
  ];
  return (
    <>
      <p className="figure mt-4 text-4xl leading-none font-extrabold tracking-tight tabular-nums sm:text-5xl">
        {format(expected.total)}
      </p>
      <Bar parts={parts} />
      <div className="mt-2">
        {parts.map(
          ({ amount, color, label, sheet, shown }) =>
            shown && (
              <Row
                key={sheet}
                color={color}
                label={label}
                amount={format(amount)}
                onClick={detail ? () => show(sheet) : undefined}
              />
            ),
        )}
      </div>
      {none && (
        <p className="mt-1 text-sm text-muted">
          No recurring payments forecast for {periodName(next_month, true)}
        </p>
      )}
      {!detail && (
        <p className="mt-1 text-sm text-muted">
          Details aren’t available right now.
        </p>
      )}
    </>
  );
}
type Sheet = "due" | "other";
function ComingUp({
  recurring: { payments, upcoming },
  open,
}: {
  recurring: Recurring;
  open?: OpenPayment;
}) {
  const categories = useCategories();
  const remaining = new Map(payments.map((p) => [p.id, p]));
  const soon = [];
  for (const due of upcoming) {
    const payment = remaining.get(due.id);
    if (!payment) continue;
    remaining.delete(due.id);
    soon.push({ due, payment });
    if (soon.length === 3) break;
  }
  if (!soon.length) return null;
  return (
    <>
      <h3 className="mt-6 font-semibold">Coming up</h3>
      <ul className="mt-2 grid grid-cols-1 gap-1 sm:grid-cols-3 sm:gap-4">
        {soon.map(({ due, payment }) => (
          <li key={due.id}>
            <Link
              {...paymentLink(due.id, open)}
              className="flex min-h-13 items-center gap-3 rounded-xl hover:bg-page focus-visible:outline-2"
            >
              <CategoryIcon
                category={payment.category}
                categories={categories}
              />
              <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-x-2 sm:block">
                <span className="block text-sm text-muted">
                  {merchant(payment.name)},{" "}
                  <span className="whitespace-nowrap">
                    {dayLabel(due.due_on)}
                  </span>
                </span>
                <span className="ml-auto block font-bold tabular-nums">
                  {payment.varies && "about "}
                  {money(due.amount)}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
type Show = (target: Target, focus: () => void) => void;
type SavedMonth = NonNullable<Forecast["ahead"]["saved"]>;
function savedParts({ in_cash, moved, saved }: SavedMonth) {
  if (!saved || amountDirection(saved) !== "in" || !in_cash || !moved)
    return [];
  const parts = [
    {
      amount: in_cash,
      color: "bg-mist",
      label: in_cash.startsWith("-") ? "taken from cash" : "in cash",
    },
    {
      amount: moved,
      color: "bg-action",
      label: moved.startsWith("-")
        ? "back from savings and investments"
        : "to savings and investments",
    },
  ];
  if (in_cash.startsWith("-")) parts.reverse();
  return parts.filter((p) => amountDirection(p.amount) !== "none");
}
function Saved({ data, show }: { data: SavedMonth; show: Show }) {
  const { overspent, month, saved, partial, percent } = data;
  const parts = savedParts(data);
  const share = Math.round(Number(percent));
  return (
    <div className="mt-auto pt-6">
      <button
        aria-haspopup="dialog"
        className="w-full border-t border-alert-middle pt-4.5 text-left tabular-nums focus-visible:outline-2"
        onClick={(event) => {
          const button = event.currentTarget;
          show({ compare: false, period: month }, () => button.focus());
        }}
      >
        <span className="flex flex-wrap justify-between gap-x-2 font-semibold">
          <span>
            {overspent ? "Overspent" : "Saved"} in {periodName(month, true)}
            {partial && " (partial)"}
          </span>
          <span className="ml-auto">
            {money(overspent ?? saved)}
            {parts.length > 0 && percent != null && (
              <span className="font-normal text-muted">
                , {share || "under 1"}%
              </span>
            )}
          </span>
        </span>
        {parts.length > 0 && (
          <>
            <Bar parts={parts} small />
            <span className="mt-2 flex justify-between gap-3 text-sm text-muted">
              {parts.map(({ amount, label }, i) => (
                <span
                  key={label}
                  className={i ? "ml-auto shrink-[999] text-right" : ""}
                >
                  {money(magnitude(amount))} {label}
                </span>
              ))}
            </span>
          </>
        )}
      </button>
    </div>
  );
}
export function LookingAhead({
  ahead,
  recurring,
  open,
  show,
  forecast = false,
  loadMonth,
}: Forecast & {
  open?: OpenPayment;
  show: Show;
  forecast?: boolean;
  loadMonth: LoadMonth;
}) {
  const [sheet, setSheet] = useState<Sheet>();
  const close = () => setSheet(undefined);
  const { expected, next_month } = ahead;
  const detail = expected && explained(expected);
  const count = detail?.due.length ?? 0;
  return (
    <Tile
      name={forecast ? "Forecast" : "Looking ahead"}
      size="Looking ahead"
      note={"Likely costs in " + periodName(ahead.next_month, !forecast)}
      link={
        recurring.payments.length
          ? { href: recurringPath, label: "All recurring" }
          : undefined
      }
    >
      <Estimate {...ahead} show={setSheet} />
      <ComingUp recurring={recurring} open={open} />
      {count > 0 && (
        <button
          type="button"
          aria-haspopup="dialog"
          className="mt-1 flex min-h-11 items-center gap-1 self-start rounded-lg text-sm font-semibold focus-visible:outline-2"
          onClick={() => setSheet("due")}
        >
          {count === 1 ? "1 payment due" : `All ${count} payments due`}
          <ChevronRight aria-hidden size={18} />
        </button>
      )}
      {/* The demo is the same for everyone, so nothing can be set there. */}
      {forecast && open && (
        <Link
          href="/transactions"
          className="flex min-h-11 items-center self-start text-sm text-muted underline underline-offset-4 focus-visible:outline-2"
        >
          Missing a bill? Add it from Transactions
        </Link>
      )}
      {ahead.saved && <Saved data={ahead.saved} show={show} />}
      {sheet === "due" && detail && (
        <DueSheet
          month={next_month}
          total={expected!.recurring}
          due={detail.due}
          open={open}
          close={close}
        />
      )}
      {sheet === "other" && detail && (
        <OtherSheet
          other={expected!.other}
          months={detail.months}
          load={loadMonth}
          close={close}
        />
      )}
    </Tile>
  );
}
