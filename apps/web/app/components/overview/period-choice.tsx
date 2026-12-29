import Link from "next/link";
import { TrendingUp } from "lucide-react";
import { PERIODS, type Period } from "./period";

/**
 * One choice for net worth, cash flow and categories. It is beside the page's title, and
 * above the scene on phones.
 */
export function PeriodChoice({
  period,
  hidden = false,
  changing = false,
  message = "",
  onChoose,
}: {
  period: Period;
  /** Without an account there is nothing to choose. It keeps its place on the page. */
  hidden?: boolean;
  /** While the old figures are still on screen. */
  changing?: boolean;
  /** For screen readers, which don't see the figures change. */
  message?: string;
  /** Left out while the page loads. */
  onChoose?: (period: Period) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-2 sm:absolute sm:right-0 sm:bottom-full sm:pb-4">
      <Link
        href="/trends"
        className="inline-flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-full text-action hover:bg-white focus-visible:outline-2 focus-visible:outline-offset-2 sm:px-3"
      >
        <TrendingUp aria-hidden size={20} />
        <span className="max-sm:sr-only font-semibold">Trends</span>
      </Link>
      <div
        role="group"
        aria-label="Period"
        className={`flex flex-wrap gap-1 rounded-[1.75rem] bg-white p-1 ${hidden ? "invisible" : ""}`}
      >
        {PERIODS.map((option) => (
          <button
            key={option.name}
            type="button"
            aria-pressed={option === period}
            disabled={!onChoose}
            onClick={() => onChoose?.(option)}
            className={`min-h-11 min-w-14 flex-1 rounded-full px-2 text-[0.9375rem] font-semibold hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-pressed:bg-ink aria-pressed:text-white forced-colors:aria-pressed:outline-2 ${changing && option === period ? "motion-safe:animate-pulse" : ""}`}
          >
            {option.name}
            <span className="sr-only"> ({option.words})</span>
          </button>
        ))}
      </div>
      <p role="status" className="sr-only">
        {message}
      </p>
    </div>
  );
}
