"use client";

import { useId, useMemo } from "react";
import { axisFormatter } from "../charts/charts-format";
import { Ground } from "./ground";
import {
  drawHills,
  type Gap,
  HEIGHT,
  scaleOf,
  type Span,
  WIDTH,
  yOf,
} from "./hills";
import { useSceneSlider } from "./use-scene-slider";

/** How many names of months or days fit, and what hides the others at that size. */
const NAMES = [
  ["max-sm:hidden", 5],
  ["sm:max-lg:hidden", 16],
  ["lg:hidden", 32],
] as const;
const across = (x: number) => `${(x / WIDTH) * 100}%`;
const down = (y: number) => `${(y / HEIGHT) * 100}%`;

/**
 * They sit above the first gap. Without one they stay on the page, unseen, because a new
 * drawing would fly in again. The label of the highest month hides them on a phone.
 */
function Birds({ gap, highX }: { gap?: Gap; highX: number }) {
  const near = !gap || Math.abs(gap.middle - highX) < 300;
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 92 50"
      className={`hills-birds absolute w-12 -translate-x-1/2 translate-y-[-150%] overflow-visible stroke-ink sm:w-20 ${gap ? "" : "invisible"} ${near ? "max-sm:invisible" : ""}`}
      style={{
        left: across(gap?.middle ?? WIDTH / 2),
        top: down(gap?.top ?? 0),
      }}
      fill="none"
      strokeWidth="4.5"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <g>
        <path d="M4 34Q18 30 24 44Q32 28 46 26" />
        <path d="M58 12Q68 9 72 18Q78 7 88 6" />
      </g>
    </svg>
  );
}

/** The sky and what is drawn on it. Whole class names, because Tailwind only finds those. */
const tones = {
  mint: {
    label: "bg-mint",
    high: "bg-mint/80",
    hill: "fill-action",
    line: true,
    gap: "fill-mist",
    gapLabel: "bg-mist",
  },
  peach: {
    label: "bg-peach",
    high: "bg-peach/80",
    hill: "fill-ink",
    // It would only show as a step where it starts and ends.
    line: false,
    gap: "fill-ink/25",
    gapLabel: "bg-peach",
  },
};

export interface Month {
  /** Such as "Nov 2025". */
  name: string;
  /** What to write below the hill, if not the first word of the name. */
  short?: string;
  value: number | null;
  /** The amount in words, such as "$1,234.50" or "Unavailable". */
  amount: string;
  /** Drawn lighter, with a dashed line. */
  estimated?: boolean;
  /** It does not compare with the month before, so no line joins the two. */
  cut?: boolean;
}

/**
 * Months drawn as hills. It is a slider over them, so a pointer, a finger and the arrow
 * keys all pick a month, and screen readers hear each one.
 */
export function HillsScene({
  label,
  months,
  currency,
  unit = "month",
  tone = "mint",
  fromZero = false,
  selected,
  onSelect,
  describe,
}: {
  label: string;
  months: readonly Month[];
  currency: string;
  /** What each hill stands for. */
  unit?: "day" | "month";
  tone?: keyof typeof tones;
  /** Amounts that add up, such as spending, start at zero. */
  fromZero?: boolean;
  selected: number | null;
  onSelect: (index: number | null) => void;
  /** What to say about a month, after its name. */
  describe: (index: number) => string;
}) {
  const id = useId();
  const colors = tones[tone];
  const { scale, picture } = useMemo(() => {
    const values = months.map(({ value }) => value);
    const found = scaleOf(values, fromZero);
    const picture = drawHills(values, found, {
      estimated: months.map(({ estimated }) => estimated ?? false),
      cuts: months.map(({ cut }) => cut ?? false),
    });
    return { scale: found, picture };
  }, [months, fromZero]);
  const last = months.length - 1;
  const current = selected ?? last;
  /** Where a name would run into the next one, as many as fit are left. */
  const hiddenAt = (fromLast: number) =>
    NAMES.filter(([, fit]) => fromLast % Math.ceil(months.length / fit) !== 0)
      .map(([hidden]) => hidden)
      .join(" ");
  const tick = axisFormatter(
    scale ? [scale.low, scale.high] : [],
    currency,
    "en-US",
  );
  const highest = months.reduce<number | null>(
    (best, { value }, index) =>
      value !== null && (best === null || value > months[best].value!)
        ? index
        : best,
    null,
  );
  const highX = highest === null ? 0 : picture.x[highest];
  const highY = highest === null ? 0 : picture.y[highest]!;
  const widest = picture.estimates.reduce<Span | null>(
    (best, span) =>
      best && best.right - best.left >= span.right - span.left ? best : span,
    null,
  );
  // At the left, the highest month's label takes the place of the amount beside it.
  const labelled = scale?.ticks.filter(
    (value) => highX > WIDTH / 4 || Math.abs(yOf(value, scale) - highY) > 32,
  );

  const slider = useSceneSlider({
    last,
    current,
    picked: selected !== null,
    nearest(place) {
      const distances = picture.x.map((x) => Math.abs(x - place * WIDTH));
      return distances.indexOf(Math.min(...distances));
    },
    onSelect,
  });

  return (
    <div
      {...slider}
      aria-label={label}
      aria-describedby={id}
      aria-valuetext={`${months[current].name}: ${describe(current)}`}
      className="absolute inset-0 touch-pan-y rounded-b-[1.75rem] focus-visible:outline-3 focus-visible:-outline-offset-3 focus-visible:outline-ink"
    >
      <span id={id} className="sr-only">
        Use the arrow keys to read each {unit}.
      </span>
      {scale?.ticks.map((value) => (
        <div
          key={value}
          aria-hidden="true"
          className="absolute inset-x-0 border-t border-ink/15"
          style={{ top: down(yOf(value, scale)) }}
        />
      ))}
      <Birds
        gap={picture.gaps[0]}
        highX={highest === null ? Infinity : highX}
      />
      <svg
        aria-hidden="true"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        preserveAspectRatio="none"
        className="hills absolute inset-0 size-full overflow-hidden"
      >
        <g>
          <path data-part="mist" d={picture.mist} className={colors.gap} />
          <path data-part="hill" d={picture.hill} className={colors.hill} />
          {picture.estimate && (
            <path
              data-part="estimate"
              d={picture.estimate}
              className="fill-estimate"
            />
          )}
          {colors.line &&
            [picture.line, picture.estimateLine].map(
              (line, index) =>
                line && (
                  <path
                    key={index}
                    data-part={index ? "estimate-line" : "line"}
                    d={line}
                    fill="none"
                    strokeLinecap={index ? "butt" : "round"}
                    strokeLinejoin="round"
                    strokeDasharray={index ? "9 7" : undefined}
                    vectorEffect="non-scaling-stroke"
                    className="stroke-ink stroke-3 sm:stroke-4"
                  />
                ),
            )}
        </g>
      </svg>
      {labelled?.map((value) => (
        <span
          key={value}
          aria-hidden="true"
          // The hills can rise behind it, so it brings its own sky.
          className={`absolute left-4 -translate-y-full rounded-md ${colors.label} px-1 text-xs tabular-nums sm:left-7`}
          style={{ top: down(yOf(value, scale!)) }}
        >
          {tick(value)}
        </span>
      ))}
      {highest !== null && (
        <span
          aria-hidden="true"
          // Shifted in proportion, so it stays inside the tile at both ends.
          className={`absolute rounded-md ${colors.high} px-1 text-xs font-semibold whitespace-nowrap tabular-nums sm:text-sm`}
          style={{
            left: across(highX),
            top: down(highY),
            transform: `translate(-${across(highX)}, calc(-100% - 0.625rem))`,
          }}
        >
          {months[highest].estimated ? "Estimated high" : "High"}{" "}
          {months[highest].amount}
        </span>
      )}
      {widest && widest.right - widest.left > WIDTH / 10 && (
        <span
          aria-hidden="true"
          data-part="estimate-name"
          className={`absolute bottom-[31%] -translate-x-1/2 rounded-md bg-estimate px-1 text-xs font-semibold text-white sm:text-sm ${widest.right - widest.left < WIDTH / 4 ? "max-sm:hidden" : ""}`}
          style={{ left: across(widest.middle) }}
        >
          Estimated
        </span>
      )}
      <Ground />
      {selected !== null && (
        <div
          aria-hidden="true"
          data-part="selected"
          className={`absolute bottom-9 border-l-2 forced-color-adjust-none ${picture.y[selected] === null ? "border-ink" : "border-white/80"}`}
          style={{
            left: across(picture.x[selected]),
            marginLeft: -1,
            top: down(
              picture.y[selected] ??
                picture.gaps.find(
                  ({ left, right }) =>
                    left <= picture.x[selected] && picture.x[selected] <= right,
                )!.top,
            ),
          }}
        />
      )}
      {picture.gaps.map(({ middle, left, right }) => (
        <span
          key={left}
          aria-hidden="true"
          className={`absolute bottom-[31%] rounded-md ${colors.gapLabel} -translate-x-1/2 text-center text-xs leading-tight font-semibold wrap-normal sm:text-sm`}
          style={{
            left: across(middle),
            maxWidth: across(right - left),
          }}
        >
          No data
        </span>
      ))}
      <div
        aria-hidden="true"
        className="absolute inset-x-0 bottom-3 h-5 text-xs leading-5 text-white sm:text-sm sm:leading-5 forced-colors:bg-[Canvas]"
      >
        {months.map(({ name, short }, index) => (
          <span
            key={name}
            className={`absolute -translate-x-1/2 whitespace-nowrap ${hiddenAt(last - index)} ${index === current ? "font-bold" : ""}`}
            style={{ left: across(picture.x[index]) }}
          >
            {short ?? name.split(" ")[0]}
          </span>
        ))}
      </div>
    </div>
  );
}
