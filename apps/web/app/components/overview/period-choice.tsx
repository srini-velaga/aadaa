import { PERIODS, YEAR, type Period } from "./period";

/** For net worth and its history. Beside the page's title, above the scene on phones. */
export function PeriodChoice({
  period,
  periods = PERIODS,
  whole = false,
  inline = false,
  changing = false,
  message = "",
  onChoose,
}: {
  period: Period;
  /** Those that have something to show. */
  periods?: readonly Period[];
  /** Whether the longest one holds everything there is, which is less than a year. */
  whole?: boolean;
  inline?: boolean;
  /** While the old figures are still on screen. */
  changing?: boolean;
  /** For screen readers, which don't see the figures change. */
  message?: string;
  /** Left out while the page loads. */
  onChoose?: (period: Period) => void;
}) {
  return (
    <div
      className={
        "flex items-center justify-end gap-2 " +
        (inline ? "" : "sm:absolute sm:right-0 sm:bottom-full sm:pb-4")
      }
    >
      <div
        role="group"
        aria-label={inline ? "Rolling period" : "Period"}
        className="flex flex-wrap gap-1 rounded-[1.75rem] bg-white p-1"
      >
        {periods.map((option) => (
          <button
            key={option.name}
            type="button"
            aria-pressed={option === period}
            disabled={!onChoose}
            onClick={() => onChoose?.(option)}
            className={`min-h-11 min-w-14 flex-1 rounded-full px-2 text-[0.9375rem] font-semibold hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-pressed:bg-ink aria-pressed:text-white forced-colors:aria-pressed:outline-2 ${changing && option === period ? "motion-safe:animate-pulse" : ""}`}
          >
            {whole && option === YEAR ? (
              "All"
            ) : (
              <>
                {option.name}
                <span className="sr-only"> ({option.words})</span>
              </>
            )}
          </button>
        ))}
      </div>
      <p role="status" className="sr-only">
        {message}
      </p>
    </div>
  );
}
