"use client";

import type { components } from "@finance/api-client";
import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useId, useMemo, useRef, useState } from "react";
import { axisFormatter, toPlotNumber } from "../charts/charts-format";
import {
  dayLabel,
  magnitude,
  periodName,
  type Period,
} from "../cash-flow-view/model";
import { gaps } from "../cash-flow-view/statement";
import { Ground } from "../hills/ground";
import { drawHills, GROUND, HEIGHT, scaleOf, WIDTH, yOf } from "../hills/hills";
import { BESIDE_SUN, Sun } from "../hills/sun";
import { useSceneSlider } from "../hills/use-scene-slider";
import type { AccountNames } from "../overview/coverage";
import { exactMoney, money } from "../overview/format";
import { ledgerLink, type OpenTransactions } from "../overview/period";
import { SceneAmount } from "../overview/tile";
import {
  accountName,
  amountDirection,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import { spendingOf } from "./pays";
import { sceneHead, sceneTile, tallTile } from "./scene";

export type Pace = components["schemas"]["Pace"];
type Day = Pace["days"][number];

const across = (x: number) => `${(x / WIDTH) * 100}%`;
const down = (y: number) => `${(y / HEIGHT) * 100}%`;
/** Banks are asked every day, so a day or two is no news. */
const LATE_DAYS = 3;
/** Fewer days with spending are a list, and no line to follow. */
const DRAWN_DAYS = 3;

/** The difference, and what it is from. */
export function beside({ difference, usual }: Day) {
  if (difference === null || usual === null) return null;
  const direction = amountDirection(difference);
  return direction === "none"
    ? ["The same", `as the usual ${money(usual)}`]
    : [
        `${money(magnitude(difference))} ${direction === "in" ? "above" : "below"}`,
        `the usual ${money(usual)}`,
      ];
}

/** Whether there is a line to show, whatever the age of the account. */
export function isDrawn({ days, months, through }: Pace) {
  if (through === null) return false;
  let before = "0";
  let changes = 0;
  for (const { spent } of days) {
    if (spent === null) continue;
    if (Number(spent) !== Number(before)) changes++;
    before = spent;
  }
  return months.length > 0 || changes >= DRAWN_DAYS;
}

/** The days whose number is written, without those too close to the picked one. */
function numbered(length: number, picked: number) {
  return Array.from({ length }, (_, i) => i + 1).filter(
    (day) =>
      day === picked ||
      ((day === 1 || day === length || (day % 5 === 0 && length - day > 2)) &&
        Math.abs(day - picked) > 2),
  );
}

function Picture({
  pace: { days, currency },
  known,
  picked,
  pick,
  hovered,
  hover,
}: {
  pace: Pace;
  /** How many days are known. */
  known: number;
  /** Null for the last day that is known. */
  picked: number | null;
  pick: (index: number | null) => void;
  /** The day under the mouse, until it leaves. */
  hovered: number | null;
  hover: (index: number | null) => void;
}) {
  const id = useId();
  const picture = useMemo(() => {
    const spent = days.map((day) => toPlotNumber(day.spent));
    const usual = days.map((day) => toPlotNumber(day.usual));
    const scale = scaleOf([...spent, ...usual], true);
    return {
      scale,
      spent: drawHills(spent, scale),
      usual: drawHills(usual, scale),
    };
  }, [days]);
  const { scale, spent, usual } = picture;
  const last = known - 1;
  const shown = hovered ?? picked;
  const current = shown ?? last;
  const slider = useSceneSlider({
    current,
    last,
    // A click keeps the day, so that it is still there on the way to the link below.
    picked: false,
    nearest(place) {
      const distances = spent.x
        .slice(0, known)
        .map((x) => Math.abs(x - place * WIDTH));
      return distances.indexOf(Math.min(...distances));
    },
    onSelect: (index) => {
      if (index === null) return;
      hover(null);
      pick(index === last ? null : index);
    },
    onHover: hover,
  });
  const before = useRef(picked);
  const tick = axisFormatter(
    scale ? [scale.low, scale.high] : [],
    currency,
    "en-US",
  );
  const { day } = days[current];
  return (
    <div
      {...slider}
      aria-label="Spending by day"
      aria-describedby={id}
      aria-valuetext={[
        date(day),
        `${money(days[current].spent)} spent`,
        beside(days[current])?.join(" "),
      ]
        .filter(Boolean)
        .join(", ")}
      onPointerDown={(event) => {
        before.current = picked;
        slider.onPointerDown(event);
      }}
      // The finger scrolls the page, so it picked nothing.
      onPointerCancel={() => pick(before.current)}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          hover(null);
          pick(null);
        } else slider.onKeyDown(event);
      }}
      className="absolute inset-0 touch-pan-y rounded-b-[1.75rem] focus-visible:outline-3 focus-visible:-outline-offset-3 focus-visible:outline-ink"
    >
      <span id={id} className="sr-only">
        Use the arrow keys to read each day.
      </span>
      {scale?.ticks.map((value) => (
        <div
          key={value}
          aria-hidden="true"
          className="absolute inset-x-0 border-t border-ink/15"
          style={{ top: down(yOf(value, scale)) }}
        />
      ))}
      <svg
        aria-hidden="true"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        preserveAspectRatio="none"
        className="hills absolute inset-0 size-full overflow-hidden"
      >
        <clipPath id={id + "hill"}>
          <path d={spent.hill} />
        </clipPath>
        <clipPath id={id + "sky"}>
          <path
            clipRule="evenodd"
            d={`M0 0H${WIDTH}V${HEIGHT}H0Z ${spent.hill}`}
          />
        </clipPath>
        <g>
          <path data-part="hill" d={spent.hill} className="fill-dusk" />
          {/* In the color of the hill on the sky, and of the sky on the hill. */}
          {[
            ["sky", "stroke-ink"],
            ["hill", "stroke-peach"],
          ].map(([where, color]) => (
            <path
              key={where}
              data-part={"usual-" + where}
              d={usual.line}
              fill="none"
              strokeDasharray="7 6"
              strokeWidth="3"
              vectorEffect="non-scaling-stroke"
              clipPath={`url(#${id}${where})`}
              className={color}
            />
          ))}
        </g>
      </svg>
      {scale?.ticks.map((value) => (
        <span
          key={value}
          aria-hidden="true"
          className="absolute left-4 -translate-y-full rounded-md bg-peach px-1 text-xs tabular-nums sm:left-7"
          style={{ top: down(yOf(value, scale)) }}
        >
          {tick(value)}
        </span>
      ))}
      <Ground />
      {shown !== null && (
        <div
          aria-hidden="true"
          data-part="selected"
          className="absolute top-0 border-l-2 border-ink forced-color-adjust-none"
          style={{
            left: across(spent.x[shown]),
            marginLeft: -1,
            height: down(spent.y[shown] ?? GROUND),
          }}
        />
      )}
      {shown !== null && (
        <div
          aria-hidden="true"
          className="absolute bottom-9 border-l-2 border-white/80 forced-color-adjust-none"
          style={{
            left: across(spent.x[shown]),
            marginLeft: -1,
            top: down(spent.y[shown] ?? GROUND),
          }}
        />
      )}
      <div
        aria-hidden="true"
        className="absolute inset-x-0 bottom-3 h-5 text-xs leading-5 text-paper tabular-nums sm:text-sm sm:leading-5 forced-colors:bg-[Canvas]"
      >
        {numbered(days.length, current + 1).map((number) => (
          <span
            key={number}
            className={`absolute -translate-x-1/2 ${number === current + 1 ? "font-bold underline underline-offset-4" : ""}`}
            style={{ left: across(spent.x[number - 1]) }}
          >
            {number}
          </span>
        ))}
      </div>
    </div>
  );
}

function usualMonths({ months }: Pace) {
  const first = months.at(-1)!.month;
  const last = months[0].month;
  const sameYear = first.slice(0, 4) === last.slice(0, 4);
  return `Usual is the middle of ${months.length} full months, ${periodName(first, sameYear)} to ${periodName(last)}.`;
}

const cell = "py-2 pr-4 text-right whitespace-nowrap tabular-nums";
const header = "py-2 pr-4 font-semibold";

/** What the comparison is made of, with every figure. */
function Compared({ pace }: { pace: Pace }) {
  const { days, months, ready_in, full_months, needed_months } = pace;
  const drawn = pace.through !== null;
  if (!drawn && !ready_in) return null;
  return (
    <details className="min-w-0 open:basis-full">
      <summary className="min-h-11 cursor-pointer rounded-md py-2.5 leading-6 font-semibold text-ink focus-visible:outline-2 focus-visible:outline-ink">
        How we compare
      </summary>
      {months.length > 0 && <p className="pb-2">{usualMonths(pace)}</p>}
      {months.length === 0 && ready_in && (
        <p className="pb-2">
          Your usual pace starts in {periodName(ready_in)}. It takes{" "}
          {needed_months} full months, and there{" "}
          {full_months === 1 ? "is" : "are"} {full_months || "none"} so far.
        </p>
      )}
      {drawn && (
        <div
          role="region"
          aria-label="Spending by day table"
          tabIndex={0}
          className="max-h-96 overflow-auto rounded-md text-ink focus-visible:outline-2 focus-visible:outline-ink"
        >
          {months.length > 0 && (
            <table className="mb-4 w-full border-collapse text-left">
              <caption className="sr-only">
                The months behind the usual pace
              </caption>
              <thead>
                <tr className="border-b border-muted">
                  <th scope="col" className={header}>
                    Month
                  </th>
                  <th scope="col" className={header + " text-right"}>
                    By the same day
                  </th>
                  <th scope="col" className={header + " text-right"}>
                    Whole month
                  </th>
                </tr>
              </thead>
              <tbody>
                {months.map(({ month, by_now, total }) => (
                  <tr key={month} className="border-b border-ink/10">
                    <th scope="row" className="py-2 pr-4 font-normal">
                      {periodName(month)}
                    </th>
                    <td className={cell}>{exactMoney(by_now)}</td>
                    <td className={cell}>{exactMoney(total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <table className="w-full border-collapse text-left">
            <caption className="py-2 text-left text-muted">
              Spent from the first of the month until each day
            </caption>
            <thead>
              <tr className="border-b border-muted">
                <th scope="col" className={header}>
                  Day
                </th>
                <th scope="col" className={header + " text-right"}>
                  Spent
                </th>
                <th scope="col" className={header + " text-right"}>
                  Usual
                </th>
              </tr>
            </thead>
            <tbody>
              {days.map(({ day, spent, usual }) => (
                <tr key={day} className="border-b border-ink/10">
                  <th scope="row" className="py-2 pr-4 font-normal">
                    {date(day)}
                  </th>
                  <td className={cell}>
                    {spent === null ? "–" : exactMoney(spent)}
                  </td>
                  <td className={cell}>
                    {usual === null ? "–" : exactMoney(usual)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}

/** What is missing from the amount, or why there is none. */
function missing(
  pace: Pace,
  accounts: AccountNames,
  period?: Period,
  silent: string[] = [],
) {
  const list = new Intl.ListFormat("en-US");
  const names = (ids: string[], many: string) =>
    accounts && ids.length < 3
      ? list.format(ids.map((id) => accountName(id, accounts)))
      : ids.length === 1
        ? "an account"
        : many;
  const { held_back_by: held, through } = pace;
  const since = through ?? pace.days[0].day;
  const late =
    (Date.parse(pace.as_of) - Date.parse(since)) / 86_400_000 > LATE_DAYS;
  // A day or two is not worth a line, and then the account can still be a silent one.
  const named = through === null || late ? held : [];
  const others = silent.filter((id) => !named.includes(id));
  return [
    through === null &&
      held.length > 0 &&
      `Nothing is known yet about this month from ${names(held, "some accounts")}.${late ? " Archive an account that you no longer use." : ""}`,
    through !== null &&
      held.length > 0 &&
      late &&
      `Nothing newer is known from ${names(held, "some accounts")}.`,
    period && gaps(spendingOf(period, accounts), [], [], accounts),
    others.length > 0 &&
      `No activity yet from ${names(others, others.length + " accounts")}.`,
    pace.partial &&
      "Some bank transactions could not be saved, so these amounts can be wrong.",
    through === null &&
      !held.length &&
      "Your spending appears here once an account has posted transactions in USD.",
  ].filter((text) => typeof text === "string" && text !== "") as string[];
}

/** Spending so far this month, beside the usual pace. */
export function PaceScene({
  pace,
  period,
  silent,
  accounts = null,
  onOpen,
  announce = true,
}: {
  /** Left out while loading. */
  pace?: Pace;
  /** The same month in the breakdown, once it is there. */
  period?: Period;
  /** The accounts without any activity in the month. */
  silent?: string[];
  accounts?: AccountNames;
  onOpen?: OpenTransactions;
  announce?: boolean;
}) {
  const [picked, pick] = useState<number | null>(null);
  const [hovered, hover] = useState<number | null>(null);
  const known = pace?.through ? Number(pace.through.slice(8)) : 0;
  const drawn = pace && isDrawn(pace);
  const kept = pace?.days[picked ?? known - 1];
  const day = pace?.days[hovered ?? picked ?? known - 1];
  const difference = day && beside(day);
  return (
    <div className="scene">
      <div
        className={`${sceneTile} ${drawn || !pace ? tallTile : "sm:min-h-56"}`}
      >
        {known > 0 && <Sun />}
        <div
          className={`${sceneHead} ${BESIDE_SUN} @container ${drawn || !pace ? "" : "pb-6! sm:pb-8!"}`}
        >
          <h2 className="font-semibold sm:text-lg">
            {!pace
              ? "Spending"
              : day
                ? `Spent through ${dayLabel(day.day)}`
                : `Spent in ${periodName(pace.month)}`}
          </h2>
          <SceneAmount amount={pace ? (day?.spent ?? null) : undefined} />
          {!pace && (
            <p
              className="figure mt-2 min-h-lh sm:text-lg"
              role={announce ? "status" : undefined}
            >
              Loading spending…
            </p>
          )}
          {difference && (
            <>
              <p className="figure mt-2 sm:text-lg">
                <strong>{difference[0]}</strong> {difference[1]}
              </p>
              <p
                aria-hidden="true"
                className="mt-1 flex items-center gap-2 text-sm"
              >
                <span className="w-6 border-t-[3px] border-dashed border-ink" />
                Usual spending
              </p>
            </>
          )}
          {pace &&
            missing(pace, accounts, period, silent).map((text) => (
              <p key={text} className="figure mt-1.5 text-sm leading-6">
                {text}
              </p>
            ))}
        </div>
        {(drawn || !pace) && (
          <div className="relative mt-6 min-h-44 flex-1 sm:mt-4">
            {drawn ? (
              <Picture
                pace={pace}
                known={known}
                picked={picked}
                pick={pick}
                hovered={hovered}
                hover={hover}
              />
            ) : (
              <Ground />
            )}
          </div>
        )}
      </div>
      <div className="mt-1 flex min-h-11 flex-wrap content-start items-start gap-x-8 text-sm leading-6 text-muted sm:px-2">
        {kept && (
          <Link
            prefetch={false}
            {...ledgerLink(
              { dateFrom: pace!.days[0].day, dateTo: kept.day },
              onOpen,
            )}
            className="inline-flex min-h-11 items-center gap-1 font-semibold text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            View transactions through {dayLabel(kept.day)}
            <ChevronRight size={16} aria-hidden />
          </Link>
        )}
        {pace && <Compared pace={pace} />}
      </div>
    </div>
  );
}
