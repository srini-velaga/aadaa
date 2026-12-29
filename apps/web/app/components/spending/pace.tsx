"use client";

import type { components } from "@finance/api-client";
import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useId, useMemo, useRef, useState, type ReactNode } from "react";
import { axisFormatter, toPlotNumber } from "../charts/charts-format";
import { magnitude, periodName } from "../cash-flow-view/model";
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
import { sceneHead, sceneTile } from "./monthly-spending";

export type Pace = components["schemas"]["Pace"];
type Day = Pace["days"][number];

const across = (x: number) => `${(x / WIDTH) * 100}%`;
const down = (y: number) => `${(y / HEIGHT) * 100}%`;
/** Banks are asked every day, so a day or two is no news. */
const LATE_DAYS = 3;

export function beside({ difference, usual }: Day) {
  if (difference === null || usual === null) return null;
  const direction = amountDirection(difference);
  return direction === "none"
    ? `The same as the usual ${money(usual)}`
    : `${money(magnitude(difference))} ${direction === "in" ? "above" : "below"} the usual ${money(usual)}`;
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
      isUsual: usual.some((value) => value !== null),
    };
  }, [days]);
  const { scale, spent, usual, isUsual } = picture;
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
  const end = days.length - 1;
  const usualEnd = usual.y[end];
  return (
    <div
      {...slider}
      aria-label="Spending by day"
      aria-describedby={id}
      aria-valuetext={[
        date(day),
        `${money(days[current].spent)} spent`,
        beside(days[current]),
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
        <g>
          <path data-part="hill" d={spent.hill} className="fill-dusk" />
          {/* Drawn once more in the color of the sky where the hill is behind it. */}
          {["stroke-ink", "stroke-peach"].map((color, inside) => (
            <path
              key={color}
              data-part={inside ? undefined : "usual"}
              d={usual.line}
              fill="none"
              strokeDasharray="7 6"
              strokeWidth="3"
              vectorEffect="non-scaling-stroke"
              clipPath={inside ? `url(#${id}hill)` : undefined}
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
      {isUsual && usualEnd !== null && (
        <span
          aria-hidden="true"
          className="absolute -translate-y-[calc(100%+0.625rem)] rounded-md bg-peach/80 px-1 text-xs font-semibold sm:text-sm"
          style={{ right: across(WIDTH - usual.x[end]), top: down(usualEnd) }}
        >
          Usual
        </span>
      )}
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

function Data({ pace }: { pace: Pace }) {
  const { days, months } = pace;
  return (
    <details className="min-w-0 basis-full text-ink">
      <summary className="min-h-11 cursor-pointer rounded-md py-2.5 leading-6 font-semibold focus-visible:outline-2 focus-visible:outline-ink">
        View data
      </summary>
      <div
        role="region"
        aria-label="Spending by day table"
        tabIndex={0}
        className="max-h-96 overflow-auto rounded-md focus-visible:outline-2 focus-visible:outline-ink"
      >
        {months.length > 0 && (
          <table className="mb-4 w-full border-collapse text-left">
            <caption className="py-2 text-left text-muted">
              {usualMonths(pace)}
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
    </details>
  );
}

/** Why there is no comparison, or why it ends early. */
function note(
  { months, ready_in, full_months, needed_months, ...pace }: Pace,
  accounts: AccountNames,
) {
  const names = accounts
    ? pace.held_back_by.map((id) => accountName(id, accounts)).join(", ")
    : "an account";
  const since = pace.through ?? pace.days[0].day;
  const late =
    (Date.parse(pace.as_of) - Date.parse(since)) / 86_400_000 > LATE_DAYS;
  return [
    pace.held_back_by.length > 0 &&
      (pace.through === null
        ? `Nothing is known yet about this month from ${names}.${late ? " Archive an account that you no longer use." : ""}`
        : late &&
          `Nothing newer is known from ${names}, so the comparison ends there.`),
    pace.partial &&
      "Some bank transactions could not be saved, so these amounts can be wrong.",
    months.length === 0 &&
      ready_in &&
      `Your usual pace starts in ${periodName(ready_in)}. It takes ${needed_months} full months, and there ${full_months === 1 ? "is" : "are"} ${full_months || "none"} so far.`,
    pace.through === null &&
      !pace.held_back_by.length &&
      "Your spending appears here once an account has posted transactions in USD.",
  ].filter((text) => typeof text === "string");
}

/** Spending so far this month, beside the usual pace. */
export function PaceScene({
  pace,
  accounts = null,
  onOpen,
  announce = true,
  children,
}: {
  /** What the figures cover. */
  children?: ReactNode;
  /** Left out while loading. */
  pace?: Pace;
  accounts?: AccountNames;
  onOpen?: OpenTransactions;
  announce?: boolean;
}) {
  const [picked, pick] = useState<number | null>(null);
  const [hovered, hover] = useState<number | null>(null);
  const known = pace?.through ? Number(pace.through.slice(8)) : 0;
  const kept = pace?.days[picked ?? known - 1];
  const day = pace?.days[hovered ?? picked ?? known - 1];
  const drawn = pace && known > 0;
  return (
    <div className="scene">
      <div className={sceneTile}>
        {drawn && <Sun />}
        <div className={`${sceneHead} ${BESIDE_SUN} @container`}>
          <h2 className="font-semibold sm:text-lg">
            {!pace
              ? "Spending"
              : day
                ? `Spent by ${date(day.day)}`
                : `Spent in ${periodName(pace.month)}`}
          </h2>
          <SceneAmount amount={pace ? (day?.spent ?? null) : undefined} />
          <p
            className="figure mt-2 min-h-lh sm:text-lg"
            role={!pace && announce ? "status" : undefined}
          >
            {pace
              ? day
                ? (beside(day) ?? "No usual pace yet")
                : "No comparison yet"
              : "Loading spending…"}
          </p>
        </div>
        <div className="relative mt-8 min-h-44 flex-1 sm:mt-6">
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
      </div>
      {/* As tall as it will be, so that nothing below moves when the figures arrive. */}
      <div className="mt-3 flex min-h-50 flex-wrap content-start items-center gap-x-8 text-sm leading-6 text-muted sm:min-h-39 sm:px-2">
        {pace && (
          <>
            {note(pace, accounts).map((text) => (
              <p key={text} className="basis-full">
                {text}
              </p>
            ))}
            {pace.months.length > 0 && (
              <p className="basis-full">{usualMonths(pace)}</p>
            )}
            {kept && (
              <Link
                prefetch={false}
                {...ledgerLink(
                  { dateFrom: pace.days[0].day, dateTo: kept.day },
                  onOpen,
                )}
                className="inline-flex min-h-11 items-center gap-1 font-semibold text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
              >
                View transactions through {date(kept.day)}
                <ChevronRight size={16} aria-hidden />
              </Link>
            )}
            <div className="min-w-0 basis-full text-ink">{children}</div>
            {drawn && <Data pace={pace} />}
          </>
        )}
      </div>
    </div>
  );
}
