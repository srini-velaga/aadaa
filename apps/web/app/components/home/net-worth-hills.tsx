import { toPlotNumber } from "../charts/charts-format";
import { drawHills, GROUND, type Scale, WIDTH } from "../hills/hills";

type Point = { period: string; amount: string | null };

const across = (x: number) => `${(x / WIDTH) * 100}%`;

function month(period: string) {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(period + "-01T00:00:00Z"));
}

/**
 * A still picture of the hills on Overview. Unknown months stay pale gaps. It ends where
 * the scale starts, because the ink ground would run into the ink around the card.
 */
export function NetWorthHills({
  history,
  scale,
}: {
  history: readonly Point[];
  scale: Scale | null;
}) {
  const { hill, line, mist, gaps } = drawHills(
    history.map(({ amount }) => toPlotNumber(amount)),
    scale,
  );
  const first = month(history[0].period);
  const last = month(history[history.length - 1].period);
  const missing = history
    .filter(({ amount }) => amount === null)
    .map(({ period }) => month(period))
    .join(", ");
  return (
    <div
      role="img"
      aria-label={`Net worth from ${first} to ${last}${missing && `, with no data for ${missing}`}`}
      className="relative mt-auto h-56 overflow-hidden sm:h-64"
    >
      <svg
        viewBox="0 0 100 100"
        className="absolute top-[38%] left-[90%] size-16 -translate-1/2 fill-sun sm:size-24"
      >
        <circle cx="50" cy="50" r="50" />
      </svg>
      <svg
        viewBox={`0 0 ${WIDTH} ${GROUND}`}
        preserveAspectRatio="none"
        className="absolute inset-0 size-full"
      >
        <path d={mist} className="fill-mist" />
        <path d={hill} className="fill-action" />
        <path
          d={line}
          fill="none"
          strokeWidth="3"
          strokeLinecap="round"
          strokeLinejoin="round"
          vectorEffect="non-scaling-stroke"
          className="stroke-ink"
        />
      </svg>
      {gaps.map(({ middle, left, right }) => (
        <span
          key={left}
          className="absolute bottom-12 min-w-min -translate-x-1/2 rounded-md bg-mist text-center text-xs leading-tight font-semibold wrap-normal"
          style={{ left: across(middle), maxWidth: across(right - left) }}
        >
          No data
        </span>
      ))}
      <p className="absolute inset-x-5 bottom-3 flex justify-between gap-2 text-xs leading-5 text-white forced-colors:bg-[Canvas] sm:inset-x-6 sm:text-sm sm:leading-5">
        <span className="bg-action">{first}</span>
        <span className="bg-action">{last}</span>
      </p>
    </div>
  );
}
