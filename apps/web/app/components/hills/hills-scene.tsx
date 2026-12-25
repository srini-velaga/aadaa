"use client";

import {
  useEffect,
  useId,
  useMemo,
  useRef,
  type FocusEvent,
  type KeyboardEvent,
  type PointerEvent,
} from "react";
import { axisFormatter } from "../charts/charts-format";
import { drawHills, type Gap, HEIGHT, scaleOf, WIDTH, yOf } from "./hills";

/** At most this many month names fit on a phone. */
const NAMES_ON_PHONE = 5;
const across = (x: number) => `${(x / WIDTH) * 100}%`;
const down = (y: number) => `${(y / HEIGHT) * 100}%`;

/** The ground, which stays in place through loading, data and failures. */
export function Ground() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 1000 100"
      preserveAspectRatio="none"
      className="absolute inset-x-0 bottom-0 h-[29%] w-full fill-ink"
    >
      <path d="M0 40C160 6 300 28 470 38C660 49 820 2 1000 20V100H0Z" />
    </svg>
  );
}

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
  value: number | null;
  /** The exact amount, or "Unavailable". */
  amount: string;
}

/**
 * Months drawn as hills. It is a slider over them, so a pointer, a finger and the arrow
 * keys all pick a month, and screen readers hear each one.
 */
export function HillsScene({
  label,
  months,
  currency,
  tone = "mint",
  fromZero = false,
  selected,
  onSelect,
  describe,
}: {
  label: string;
  months: readonly Month[];
  currency: string;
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
    return { scale: found, picture: drawHills(values, found) };
  }, [months, fromZero]);
  const last = months.length - 1;
  const current = selected ?? last;
  const every = Math.ceil(months.length / NAMES_ON_PHONE);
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
  // At the left, the highest month's label takes the place of the amount beside it.
  const labelled = scale?.ticks.filter(
    (value) => highX > WIDTH / 4 || Math.abs(yOf(value, scale) - highY) > 32,
  );

  function pick(event: PointerEvent) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    const x = ((event.clientX - left) / width) * WIDTH;
    const distances = picture.x.map((position) => Math.abs(position - x));
    onSelect(distances.indexOf(Math.min(...distances)));
  }

  function handleKeyDown(event: KeyboardEvent) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const targets: Record<string, number | null> = {
      ArrowRight: Math.min(current + 1, last),
      ArrowUp: Math.min(current + 1, last),
      ArrowLeft: Math.max(current - 1, 0),
      ArrowDown: Math.max(current - 1, 0),
      Home: 0,
      End: last,
      Escape: null,
    };
    if (!Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    onSelect(targets[event.key]);
  }

  // A month picked by touch stays until the next touch elsewhere, which need not move the
  // focus.
  const scene = useRef<HTMLDivElement>(null);
  const picked = selected !== null;
  useEffect(() => {
    if (!picked) return;
    function clear({ target }: Event) {
      if (!scene.current?.contains(target as Node)) onSelect(null);
    }
    document.addEventListener("pointerdown", clear);
    return () => document.removeEventListener("pointerdown", clear);
  }, [picked, onSelect]);

  const slider = {
    role: "slider",
    tabIndex: 0,
    "aria-label": label,
    "aria-describedby": id,
    "aria-orientation": "horizontal" as const,
    "aria-valuemin": 1,
    "aria-valuemax": last + 1,
    "aria-valuenow": current + 1,
    "aria-valuetext": `${months[current].name}: ${describe(current)}`,
    onKeyDown: handleKeyDown,
    onPointerDown: pick,
    onPointerMove: pick,
    // A finger always leaves when it lifts.
    onPointerLeave: (event: PointerEvent) => {
      if (event.pointerType !== "touch") onSelect(null);
    },
    onPointerCancel: () => onSelect(null),
    onBlur: (event: FocusEvent) => {
      if (event.currentTarget === event.target) onSelect(null);
    },
  };

  return (
    <div
      ref={scene}
      {...slider}
      className="absolute inset-0 touch-pan-y rounded-b-[1.75rem] focus-visible:outline-3 focus-visible:-outline-offset-3 focus-visible:outline-ink"
    >
      <span id={id} className="sr-only">
        Use the arrow keys to read each month.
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
        viewBox="0 0 100 100"
        className="hills-sun absolute left-[90%] top-[22%] size-21 -translate-1/2 overflow-visible fill-sun sm:size-36"
      >
        <circle cx="50" cy="50" r="50" />
      </svg>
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
          {colors.line && (
            <path
              data-part="line"
              d={picture.line}
              fill="none"
              strokeLinecap="round"
              strokeLinejoin="round"
              vectorEffect="non-scaling-stroke"
              className="stroke-ink stroke-3 sm:stroke-4"
            />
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
          High {months[highest].amount}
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
        {months.map(({ name }, index) => (
          <span
            key={name}
            className={`absolute -translate-x-1/2 whitespace-nowrap ${(last - index) % every === 0 ? "" : "max-sm:hidden"} ${index === current ? "font-bold" : ""}`}
            style={{ left: across(picture.x[index]) }}
          >
            {name.split(" ")[0]}
          </span>
        ))}
      </div>
    </div>
  );
}
