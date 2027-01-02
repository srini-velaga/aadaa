import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { palette } from "../../palette";
import { useCategories } from "../category-list";
import type { AccountNames } from "../overview/coverage";
import { exactMoney, money } from "../overview/format";
import { BigAmount, linkClass } from "../overview/tile";
import {
  accountName,
  amountDirection,
} from "../transactions/transactions.format";
import { ribbon, stack } from "./charts";
import {
  changes,
  comparison,
  dates,
  dayLabel,
  goesOn,
  magnitude,
  nonzero,
  periodName,
  size,
  totals,
  type incomeBefore,
  type Line,
  type Period,
  type Recap,
} from "./model";

type Selection = { selected?: string; pick: (line: Line) => void };

/** A whole percentage. Something under one is not nothing. */
function share(percent: string) {
  const whole = Math.round(Number(percent));
  return whole || !Number(percent) ? `${whole}%` : "under 1%";
}

/** Which accounts are not known for all of a period, and since when. */
export function gaps(
  p: Period,
  missing: string[],
  empty: string[],
  accounts: AccountNames,
) {
  const list = new Intl.ListFormat("en-US");
  const late = p.late ?? [];
  const others = missing.filter(
    (id) => !late.some(({ account_id }) => account_id === id),
  );
  const names = (ids: string[]) =>
    accounts
      ? list.format(ids.map((id) => accountName(id, accounts)))
      : ids.length > 1
        ? "some accounts"
        : "an account";
  return [
    ...[...new Set(late.map(({ first }) => first))].map((day) => {
      const ids = late.filter(({ first }) => first === day);
      return `Activity from ${names(ids.map(({ account_id }) => account_id))} starts ${dayLabel(day)}.`;
    }),
    ...(others.length
      ? [
          `Part of ${periodName(p.period, true)} is missing from ${names(others)}. That may need a new sign-in or a newer file.`,
        ]
      : []),
    ...(empty.length
      ? [
          `No transactions in ${list.format(empty.map((month) => periodName(month, true)))}.`,
        ]
      : []),
  ].join(" ");
}

/** What was kept, or only what is known where that can't be said. */
export function Headline({
  period: p,
  asOf,
  recap,
  missing,
  empty = [],
  known,
  unchecked = false,
  accounts,
  numbers,
  action,
}: {
  period: Period;
  asOf: string;
  recap?: Recap;
  /** The accounts that a finished month of it has a gap from. */
  missing: string[];
  /** Its finished months without any transaction. */
  empty?: string[];
  known: boolean;
  /** Whether nobody could look for gaps in its finished months. */
  unchecked?: boolean;
  accounts: AccountNames;
  /** Where nothing below says the income and the spending. */
  numbers: "always" | "phone";
  action?: ReactNode;
}) {
  if (p.net === null)
    return (
      <p className="py-2 text-lg font-semibold">
        No transactions in {periodName(p.period)}
      </p>
    );
  const over = amountDirection(p.net) === "out";
  const covered = dates(p, asOf);
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <p className="font-semibold">
          {!known
            ? "Recorded spending"
            : over
              ? "Spent above income"
              : "You kept"}
        </p>
        <p className="mt-1.5">
          <BigAmount
            amount={known ? magnitude(p.net) : p.spending}
            className="text-[clamp(2.25rem,6vw,4rem)]"
          />
        </p>
        {known && recap?.percent != null && (
          <p
            className="mt-2 font-semibold"
            style={{ color: palette["on-ink-mint"] }}
          >
            {share(recap.percent)} of income
          </p>
        )}
        <p className="mt-1.5 text-sm text-muted">
          {known
            ? covered + (p.partial && !goesOn(p, asOf) ? " · Partial" : "")
            : (unchecked ? "" : "Partial coverage · ") + covered}
        </p>
        {!known && (
          <p className="mt-3 max-w-prose text-sm leading-6 text-muted">
            {p.income !== null && nonzero(p.income)
              ? `Recorded income ${money(p.income)}. `
              : "No income is known for these dates, so we can’t say what you kept. "}
            {gaps(p, missing, empty, accounts)}
            {unchecked && " We couldn’t check it for gaps."}
          </p>
        )}
      </div>
      <div className="flex items-end gap-7 max-[700px]:w-full min-[700px]:self-stretch">
        {known && (
          <dl
            className={
              "flex gap-x-7 gap-y-2 max-[700px]:w-full max-[700px]:flex-wrap max-[700px]:justify-between " +
              (numbers === "phone" ? "min-[700px]:hidden" : "")
            }
          >
            {(["income", "spending"] as const).map((name) => (
              <div key={name}>
                <dt className="text-sm text-muted capitalize">{name}</dt>
                <dd className="mt-0.5 text-lg font-bold tabular-nums">
                  {money(p[name])}
                </dd>
              </div>
            ))}
          </dl>
        )}
        {action}
      </div>
    </div>
  );
}

const HEIGHT = 168;

/** Income on the left and where it ended up on the right, in proportion. */
export function Ribbons({
  left,
  right,
}: Pick<NonNullable<ReturnType<typeof totals>>, "left" | "right">) {
  const total = left.reduce((all, line) => all + size(line.amount), 0) || 1;
  const sides = [left, right].map((lines) => stack(lines, HEIGHT / total, 64));
  const height = Math.max(HEIGHT + 46, ...sides.map((side) => side.height));
  // What is left of the height goes between the rows, or around a single one.
  const [from, to] = sides.map(({ rows, height: used }) =>
    rows.map((row, i) => ({
      ...row,
      y:
        row.y +
        (height - used) * (rows.length > 1 ? i / (rows.length - 1) : 1 / 2),
    })),
  );
  // Both sides have the same total, so each ribbon is where a part of one meets one of
  // the other.
  const parts = from.flatMap((source) =>
    to.flatMap((end) => {
      const top = Math.max(source.through, end.through);
      const h = Math.min(source.through + source.h, end.through + end.h) - top;
      if (h <= 0.001) return [];
      return {
        key: source.line.key + end.line.key,
        d: ribbon(
          2,
          source.y + top - source.through,
          98,
          end.y + top - end.through,
          h,
        ),
        fill: source.line.key === "income" ? end.line.fill : source.line.fill,
      };
    }),
  );
  return (
    <div className="border-t border-white/20 pt-4 max-[700px]:hidden">
      <div
        className="grid grid-cols-[min(26%,9rem)_1fr_min(34%,11rem)] gap-x-3"
        style={{ height: height / 16 + "rem" }}
      >
        {[from, to].map((rows, i) => (
          <ul
            key={i}
            aria-label={i ? "Where it went" : "Where it came from"}
            className={
              "relative row-start-1 " + (i ? "col-start-3" : "col-start-1")
            }
          >
            {rows.map(({ line, y, h }) => (
              <li
                key={line.key}
                className="absolute w-full -translate-y-1/2 leading-6 font-semibold"
                style={{ top: ((y + h / 2) / height) * 100 + "%" }}
              >
                <span className="block" style={{ color: line.fill }}>
                  {line.name}
                </span>
                <span className="block text-lg font-bold tabular-nums">
                  {money(line.amount)}
                </span>
              </li>
            ))}
          </ul>
        ))}
        <svg
          aria-hidden
          data-ribbons
          className="col-start-2 row-start-1 h-full w-full min-w-0"
          viewBox={`0 0 100 ${height}`}
          preserveAspectRatio="none"
        >
          {parts.map(({ key, d, fill }) => (
            <path key={key} d={d} fill={fill} opacity={0.48} />
          ))}
          {[from, to].map((rows, i) =>
            rows.map(({ line, y, h }) => (
              <rect
                key={line.key}
                data-end={line.key}
                x={i ? 98 : 0}
                y={y}
                width={2}
                height={Math.max(2, h)}
                fill={line.fill}
              />
            )),
          )}
        </svg>
      </div>
    </div>
  );
}

const heading = "text-lg font-bold tracking-tight";
const columns =
  "grid gap-x-9 gap-y-6 @min-[38rem]:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]";

function Row({
  line,
  amount,
  spoken,
  selected,
  pick,
}: Selection & { line: Line; amount: string; spoken?: string }) {
  const content = (
    <>
      <span
        aria-hidden
        className="size-2.5 shrink-0 rounded"
        style={{ background: line.fill }}
      />
      <span className="min-w-0 grow">{line.name}</span>
      <span className="shrink-0 text-right tabular-nums">{amount}</span>
    </>
  );
  const layout = "flex min-h-12 w-full items-center gap-2.5 py-2 text-left";
  return (
    <li className="border-b border-white/15 last:border-0">
      {line.category || line.items ? (
        <button
          type="button"
          data-line={line.key}
          aria-expanded={line.key === selected}
          aria-label={spoken}
          onClick={() => pick(line)}
          className={
            layout +
            " -mx-2 w-[calc(100%+1rem)]! rounded-xl px-2 hover:bg-on-ink-control aria-expanded:bg-on-ink-raised"
          }
        >
          {content}
          <ChevronRight aria-hidden size={16} className="shrink-0 text-muted" />
        </button>
      ) : (
        <div className={layout}>{content}</div>
      )}
    </li>
  );
}

/** Every amount by name, spending first. */
export function Lists({
  left,
  right,
  detail,
  incomeLink,
  selected,
  pick,
}: Selection & {
  left: Line[];
  right: Line[];
  detail?: ReactNode;
  /** To the income of the same dates, where one link can show all of it. */
  incomeLink?: { href: string; onNavigate: () => void };
}) {
  const [went, came] = [right, left].map((side) =>
    side.filter(({ key }) => key !== "net"),
  );
  return (
    <div className="@container">
      <div
        className={
          detail
            ? "grid min-[700px]:grid-cols-2 gap-6"
            : came.length
              ? columns
              : undefined
        }
      >
        <section className={detail ? "min-w-0 max-[700px]:hidden" : undefined}>
          <h3 className={heading}>Where it went</h3>
          {went.length ? (
            <ul className="mt-1">
              {went.map((line) => (
                <Row
                  key={line.key}
                  line={line}
                  amount={money(line.amount)}
                  selected={selected}
                  pick={pick}
                />
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-muted">No spending in this period.</p>
          )}
        </section>
        {detail ||
          (came.length > 0 && (
            <section>
              <h3 className={heading}>Where it came from</h3>
              <ul className="mt-1">
                {came.map((line) => (
                  <Row
                    key={line.key}
                    line={line}
                    amount={money(line.amount)}
                    selected={selected}
                    pick={pick}
                  />
                ))}
              </ul>
              {incomeLink && came.some(({ category }) => !category) && (
                <Link
                  prefetch={false}
                  {...incomeLink}
                  className={
                    linkClass +
                    " mt-1 inline-flex min-h-11 items-center text-sm font-medium"
                  }
                >
                  View income transactions
                </Link>
              )}
              <p className="text-sm leading-6 text-muted">
                Transfers between your accounts are excluded.
              </p>
            </section>
          ))}
      </div>
    </div>
  );
}

function moreOrLess(change: string, more = " more", less = " less") {
  const direction = amountDirection(change);
  return direction === "none"
    ? null
    : money(magnitude(change)) + (direction === "in" ? more : less);
}

function Bars({
  name,
  change,
  before,
  rows,
  fill,
  top,
}: {
  name: string;
  change: string;
  /** The period that it is compared with. */
  before: string;
  rows: [label: string, amount: string][];
  fill: string;
  /** The amount as wide as the column. */
  top: string;
}) {
  const said = moreOrLess(change);
  return (
    <section>
      <h3 className={heading}>{name}</h3>
      <p className="text-sm leading-6 text-muted">
        {said ? `${said} than ${before}` : `Unchanged from ${before}`}
      </p>
      <dl>
        {rows.map(([label, amount], i) => (
          <div key={label} className="mt-2">
            <div className="flex flex-wrap justify-between gap-x-3">
              <dt>{label}</dt>
              <dd className="tabular-nums">{money(amount)}</dd>
            </div>
            <div aria-hidden className="mt-1.5 h-1.5 rounded-full bg-white/15">
              {amountDirection(amount) === "in" && (
                <div
                  className="h-full min-w-px rounded-full"
                  style={{
                    background: fill,
                    opacity: i ? 0.6 : 1,
                    width: (100 * size(amount)) / (size(top) || 1) + "%",
                  }}
                />
              )}
            </div>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** A period beside the one before it, the largest change in spending first. */
export function Changes({
  period: p,
  asOf,
  income,
  selected,
  pick,
}: Selection & {
  period: Period;
  asOf: string;
  income: ReturnType<typeof incomeBefore>;
}) {
  const { lines, count } = changes(p, useCategories());
  const [expanded, setExpanded] = useState(() =>
    lines.slice(count).some((line) => line.key === selected),
  );
  const against = comparison(p);
  if (!p.before || !against || p.income === null || p.spending === null)
    return null;
  const now = periodName(p.period, true) + (goesOn(p, asOf) ? " so far" : "");
  const amounts = [p.spending, p.before.spending];
  if (income) amounts.push(p.income, income.income);
  const top = amounts.reduce((a, b) => (size(b) > size(a) ? b : a));
  const net =
    income &&
    (moreOrLess(income.net, " higher", " lower") ?? "The same") +
      " net cash flow";
  return (
    <>
      <p className="text-sm text-muted">
        Compared with {against.name}
        {net && " · " + net}
      </p>
      <div className="@container">
        <div className={columns}>
          <section>
            <h3 className={heading}>Spending changes</h3>
            <ul className="mt-1">
              {lines.slice(0, expanded ? undefined : count).map((line) => {
                const said = moreOrLess(line.amount) ?? "Unchanged";
                return (
                  <Row
                    key={line.key}
                    line={line}
                    amount={said}
                    spoken={`${line.name}, ${exactMoney(magnitude(line.amount))}${said.endsWith("more") ? " more" : said.endsWith("less") ? " less" : ", unchanged"}`}
                    selected={selected}
                    pick={pick}
                  />
                );
              })}
            </ul>
            {!count && !expanded && (
              <p className="mt-2 text-muted">No change of $10 or more.</p>
            )}
            {!expanded && count < lines.length && (
              <button
                type="button"
                className="min-h-11 text-muted"
                onClick={() => setExpanded(true)}
              >
                {lines.length - count} about the same
              </button>
            )}
          </section>
          <div className="space-y-6">
            {income && (
              <Bars
                name="Income"
                change={income.change}
                before={against.name}
                rows={[
                  [now, p.income],
                  [against.name, income.income],
                ]}
                fill={palette["on-ink-mint"]}
                top={top}
              />
            )}
            <Bars
              name="Spending"
              change={p.before.change}
              before={against.name}
              rows={[
                [now, p.spending],
                [against.name, p.before.spending],
              ]}
              fill={palette["on-ink-spending"]}
              top={top}
            />
          </div>
        </div>
      </div>
    </>
  );
}
