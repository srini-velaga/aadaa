import { ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";
import { periodName, wholeDollars } from "../cash-flow-view/model";
import { addAmounts, toPlotNumber } from "../charts/charts-format";
import {
  DueSheet,
  explained,
  OtherSheet,
  type LoadMonth,
} from "../overview/expected-detail";
import { money, signed } from "../overview/format";
import type { Ahead, OpenPayment } from "../overview/payments";
import { Tile } from "../overview/tile";
import type { Paydays } from "../paydays/draft";
import { amountDirection } from "../transactions/transactions.format";

type Expected = NonNullable<Ahead["expected"]>;

/** Confirmed pay of the same month, where there is any. */
function expectedPay(income: Paydays | undefined, month: string) {
  // An older API does not say it.
  const pay = income?.next_month;
  return pay?.month.startsWith(month) && amountDirection(pay.amount) === "in"
    ? {
        amount: pay.amount,
        about: pay.about,
        // One that did not come may be missing from it, so nothing follows from it.
        sure: !income?.paydays.some(({ state }) => state === "stopped"),
      }
    : null;
}
/** Whole dollars, unless something would then seem not to add up. */
function rounded(sums: [total: string, parts: string[]][]) {
  const whole = (amount: string) => wholeDollars(amount).replace(/[$,]/g, "");
  return sums.every(
    ([total, parts]) =>
      Number(addAmounts(parts.map(whole))) === Number(whole(total)),
  )
    ? wholeDollars
    : money;
}

function Row({
  color,
  label,
  amount,
  onClick,
}: {
  color?: string;
  label: string;
  amount: string;
  onClick?: () => void;
}) {
  const content = (
    <>
      {color && (
        <span
          className={
            "size-2.5 shrink-0 rounded-xs forced-colors:border " + color
          }
        />
      )}
      <span className="min-w-0 flex-1">{label}</span>
      <span className="text-right font-bold tabular-nums">{amount}</span>
    </>
  );
  const row = "flex min-h-11 w-full items-center gap-2 text-left text-sm";
  return onClick ? (
    <button
      type="button"
      aria-haspopup="dialog"
      className={row + " rounded-lg focus-visible:outline-2"}
      onClick={onClick}
    >
      {content}
      <ChevronRight aria-hidden size={18} className="shrink-0" />
    </button>
  ) : (
    <div className={row}>{content}</div>
  );
}

/** Next month from past spending and what is scheduled. It is no balance. */
export function Estimate({
  ahead,
  bills,
  income,
  open,
  loadMonth,
}: {
  ahead: Ahead;
  /** Whether any recurring payment is known. */
  bills: boolean;
  income?: Paydays;
  open?: OpenPayment;
  loadMonth: LoadMonth;
}) {
  const { expected, next_month: month, ready_in } = ahead;
  const name = periodName(month, true);
  if (!expected)
    return (
      <Tile name={periodName(month)}>
        <p className="mt-2 text-sm leading-6 text-muted">
          There isn’t enough spending history to estimate {name} yet.
          {ready_in && ` It can be ready in ${periodName(ready_in, true)}.`}
        </p>
      </Tile>
    );
  return (
    <section
      aria-label={`Estimated ${name} costs`}
      className="min-w-0 rounded-[1.75rem] bg-mint p-5 sm:p-7"
    >
      <h2 className="font-semibold">Estimated {name} costs</h2>
      <Parts
        expected={expected}
        month={month}
        bills={bills}
        pay={expectedPay(income, month)}
        open={open}
        loadMonth={loadMonth}
      />
    </section>
  );
}

function Parts({
  expected,
  month,
  bills,
  pay,
  open,
  loadMonth,
}: {
  expected: Expected;
  month: string;
  bills: boolean;
  pay: ReturnType<typeof expectedPay>;
  open?: OpenPayment;
  loadMonth: LoadMonth;
}) {
  const [sheet, setSheet] = useState<"due" | "other">();
  const close = () => setSheet(undefined);
  const { total, recurring, other } = expected;
  const detail = explained(expected);
  const difference = pay?.sure
    ? addAmounts([
        pay.amount,
        amountDirection(total) === "out" ? total.slice(1) : "-" + total,
      ])
    : null;
  const format = rounded([
    [total, [recurring, other]],
    ...(pay && difference
      ? [[pay.amount, [total, difference]] as [string, string[]]]
      : []),
  ]);
  const due = amountDirection(recurring) !== "none";
  const more = amountDirection(other) !== "none";
  const sizes = [recurring, other].map((each) => toPlotNumber(each) ?? 0);
  const past = detail ? () => setSheet("other") : undefined;
  let split: ReactNode = null;
  if (due)
    split = (
      <>
        {sizes.every((size) => size > 0) && (
          <div aria-hidden className="mt-5 flex h-2.5 gap-0.5">
            {["bg-action", "bg-estimate"].map((color, i) => (
              <span
                key={color}
                className={
                  "min-w-1 basis-0 rounded forced-colors:border " + color
                }
                style={{ flexGrow: sizes[i] * 100 }}
              />
            ))}
          </div>
        )}
        <div className="mt-2">
          <Row
            color="bg-action"
            label="Scheduled bills"
            amount={format(recurring)}
            onClick={detail ? () => setSheet("due") : undefined}
          />
          {(more || detail) && (
            <Row
              color="bg-estimate"
              label="Other spending"
              amount={(more ? "About " : "") + format(other)}
              onClick={past}
            />
          )}
        </div>
      </>
    );
  return (
    <>
      <p className="figure mt-2 text-4xl leading-none font-extrabold tracking-tight tabular-nums sm:text-5xl">
        {format(total)}
      </p>
      <p className="mt-2 text-sm leading-6">
        {periodName(month)} · Based on past spending
      </p>
      {split ?? (
        <>
          <p className="text-sm leading-6">
            {bills
              ? `No bills are due in ${periodName(month, true)}.`
              : "No scheduled bills identified yet."}
          </p>
          {past && (
            <button
              type="button"
              aria-haspopup="dialog"
              className="flex min-h-11 items-center gap-1 rounded-lg text-sm font-semibold focus-visible:outline-2"
              onClick={past}
            >
              See past months
              <ChevronRight aria-hidden size={18} />
            </button>
          )}
        </>
      )}
      {!detail && (
        <p className="mt-1 text-sm">Details aren’t available right now.</p>
      )}
      {pay && (
        <div className="mt-2 border-t border-ink/40 pt-2">
          <Row
            label="Expected income"
            amount={(pay.about ? "About " : "") + format(pay.amount)}
          />
          {difference && (
            <Row
              label="Estimated difference"
              amount={signed(difference, format(difference))}
            />
          )}
        </div>
      )}
      {sheet === "due" && detail && (
        <DueSheet
          month={month}
          total={recurring}
          due={detail.due}
          open={open}
          close={close}
        />
      )}
      {sheet === "other" && detail && (
        <OtherSheet
          other={other}
          months={detail.months}
          load={loadMonth}
          close={close}
        />
      )}
    </>
  );
}
