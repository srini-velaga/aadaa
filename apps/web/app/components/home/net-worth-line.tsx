type Point = { period: string; amount: string | null };

const WIDTH = 560;
const HEIGHT = 170;
const EDGE = 8;

function month(period: string) {
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(period + "-01T00:00:00Z"));
}

/** A still picture of the trend. Unknown months stay shaded gaps, as on Overview. */
export function NetWorthLine({ history }: { history: readonly Point[] }) {
  const known = history.flatMap(({ amount }) => amount ?? []).map(Number);
  const low = Math.min(...known);
  const span = Math.max(...known) - low || 1;
  const step = (WIDTH - 2 * EDGE) / (history.length - 1);
  const x = (index: number) => EDGE + index * step;
  const y = (amount: string) =>
    HEIGHT - EDGE - ((Number(amount) - low) / span) * (HEIGHT - 3 * EDGE);
  const line = history
    .map(({ amount }, index) => {
      if (amount === null) return "";
      const start = index === 0 || history[index - 1].amount === null;
      return `${start ? "M" : "L"}${x(index).toFixed(1)} ${y(amount).toFixed(1)}`;
    })
    .join("");
  const gaps = history.flatMap(({ amount }, index) =>
    amount === null ? index : [],
  );
  const first = month(history[0].period);
  const last = month(history[history.length - 1].period);
  const missing = gaps.map((index) => month(history[index].period)).join(", ");
  const end = history[history.length - 1].amount;
  return (
    <div className="mt-auto">
      <svg
        role="img"
        aria-label={`Net worth from ${first} to ${last}${missing && `, with no data for ${missing}`}`}
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="block w-full"
      >
        {gaps.map((index) => (
          <rect
            key={index}
            x={x(index - 1)}
            width={2 * step}
            height={HEIGHT}
            className="fill-soft"
          />
        ))}
        <path d={`M0 ${HEIGHT - 0.5}H${WIDTH}`} className="stroke-ink/15" />
        <path
          d={line}
          fill="none"
          strokeWidth="3"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="stroke-series-primary"
        />
        {end !== null && (
          <circle
            cx={x(history.length - 1)}
            cy={y(end)}
            r="5"
            className="fill-series-primary"
          />
        )}
      </svg>
      <p
        aria-hidden
        className="mt-2 flex justify-between gap-2 text-xs text-muted sm:text-sm"
      >
        <span>{first}</span>
        {missing && <span>No data for {missing}</span>}
        <span>{last}</span>
      </p>
    </div>
  );
}
