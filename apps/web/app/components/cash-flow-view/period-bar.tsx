import { ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { goesOn, periodName, type Interval, type Period } from "./model";

const arrow =
  "grid size-11 shrink-0 place-items-center rounded-full hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 disabled:text-muted";
const choice =
  "min-h-11 rounded-full px-2 text-[0.9375rem] transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 sm:px-3";

export function Choices<Value extends string>({
  label,
  values,
  value,
  busy,
  strong = false,
  onChoose,
}: {
  label: string;
  values: readonly Value[];
  value: Value;
  /** The one that is still on its way. */
  busy?: Value;
  strong?: boolean;
  onChoose: (value: Value) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-0.5">
      {values.map((each) => (
        <button
          key={each}
          type="button"
          aria-pressed={each === value}
          aria-busy={each === busy}
          className={
            choice +
            " font-semibold forced-colors:aria-pressed:outline-2 " +
            (strong
              ? "aria-pressed:bg-ink aria-pressed:text-white"
              : "text-muted aria-pressed:bg-white aria-pressed:text-ink")
          }
          onClick={() => onChoose(each)}
        >
          {each[0].toUpperCase() + each.slice(1)}
        </button>
      ))}
    </div>
  );
}

/** Picks the month, quarter or year. It stands once, above what it changes. */
export function PeriodBar({
  periods,
  at,
  asOf,
  interval,
  busy,
  still = false,
  none,
  ref,
  onPick,
  onInterval,
  children,
}: {
  /** Oldest first. Those of before stay while another interval loads. */
  periods: Period[];
  at: number;
  asOf: string;
  interval: Interval;
  busy?: Interval;
  /** Whether no other period can be shown now. */
  still?: boolean;
  /** What to say while there is no period. */
  none: string;
  ref?: Ref<HTMLSelectElement>;
  onPick: (period: string) => void;
  onInterval: (interval: Interval) => void;
  /** What else changes the view. */
  children?: ReactNode;
}) {
  const step = (by: number) => () => onPick(periods[at + by].period);
  return (
    <div className="mb-3 flex min-h-11 flex-wrap items-center justify-between gap-x-1 gap-y-1 sm:gap-x-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 max-sm:contents">
        <div className="-ml-2 flex min-w-0 items-center max-sm:w-full">
          <button
            type="button"
            aria-label="Earlier"
            className={arrow}
            disabled={at <= 0 || still}
            onClick={step(-1)}
          >
            <ChevronLeft size={20} />
          </button>
          <span className="relative min-w-0">
            <select
              ref={ref}
              aria-label="Period shown"
              className="min-h-11 w-full appearance-none rounded-2xl bg-white pr-9 pl-4 font-bold text-ink focus-visible:outline-2 focus-visible:outline-offset-2"
              value={periods[at]?.period ?? ""}
              disabled={still}
              onChange={(event) => onPick(event.target.value)}
            >
              {!periods.length && <option value="">{none}</option>}
              {periods
                .map((p) => (
                  <option key={p.period} value={p.period}>
                    {goesOn(p, asOf)
                      ? periodName(p.period, interval === "month") + " so far"
                      : periodName(p.period)}
                  </option>
                ))
                .reverse()}
            </select>
            <ChevronDown
              aria-hidden
              size={18}
              className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2"
            />
          </span>
          <button
            type="button"
            aria-label="Later"
            className={arrow}
            disabled={at >= periods.length - 1 || still}
            onClick={step(1)}
          >
            <ChevronRight size={20} />
          </button>
        </div>
        <Choices
          label="Period"
          values={["month", "quarter", "year"] as const}
          value={interval}
          busy={busy}
          onChoose={onInterval}
        />
      </div>
      {children}
    </div>
  );
}
