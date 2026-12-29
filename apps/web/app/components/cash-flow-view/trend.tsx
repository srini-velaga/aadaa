import { ChartHelp } from "../charts/chart-panel";
import type { ReactNode } from "react";
import { toPlotNumber } from "../charts/charts-format";
import { drawHills, scaleOf, WIDTH, GROUND, yOf } from "../hills/hills";
import { useSceneSlider } from "../hills/use-scene-slider";
import { exactMoney } from "../overview/format";
import {
  categoryAmount,
  periodName,
  suffix,
  whole,
  type Line,
  type Period,
} from "./model";

export function Trend({
  periods,
  current,
  line,
  usual,
  asOf,
  select,
  change,
  ledger,
}: {
  periods: Period[];
  current: number;
  line: Line;
  usual?: string;
  asOf: string;
  select: (i: number) => void;
  change: string | null;
  ledger: ReactNode;
}) {
  const rows = periods.map((p) => {
    const amount = categoryAmount(p, line.key);
    const name = periodName(p.period);
    const status = suffix(p, asOf);
    return {
      name,
      status,
      label: periodName(p.period, true).slice(0, p.period.length === 4 ? 4 : 3),
      value: toPlotNumber(amount),
      text: amount === null ? "No transactions" : exactMoney(amount),
    };
  });
  const values = rows.map((row) => row.value);
  const typical = toPlotNumber(usual ?? null);
  const scale = scaleOf([...values, typical, 0], true)!;
  const { x, line: path } = drawHills(values, scale);
  const selected = rows[current];
  const slider = useSceneSlider({
    current,
    last: rows.length - 1,
    picked: false,
    nearest: (place) =>
      x.reduce(
        (best, point, i) =>
          Math.abs(point - place * WIDTH) < Math.abs(x[best] - place * WIDTH)
            ? i
            : best,
        0,
      ),
    // Keep the selection when moving to the ledger or table.
    onSelect: (i) => {
      if (i !== null && i !== current) select(i);
    },
  });
  const zero = yOf(0, scale);
  return (
    <>
      {usual && (
        <p className="flex items-center gap-2 text-sm">
          <span className="w-5 border-t-2 border-dashed" aria-hidden />
          Usual <span aria-hidden>{whole(usual)}</span>
          <span className="sr-only">{exactMoney(usual)}</span>
        </p>
      )}
      <div
        {...slider}
        onKeyDown={(event) => {
          // Escape belongs to the surrounding Flow dialog.
          if (event.key !== "Escape") slider.onKeyDown(event);
        }}
        aria-label={line.name + " spending"}
        aria-valuetext={[selected.name, selected.status, selected.text, change]
          .filter(Boolean)
          .join(", ")}
        className="relative mt-2 cursor-crosshair touch-pan-y rounded-lg focus-visible:outline-2 focus-visible:outline-offset-2"
      >
        <svg
          aria-hidden="true"
          className="h-24 w-full"
          viewBox={`0 0 ${WIDTH} ${GROUND + 24}`}
          preserveAspectRatio="none"
          stroke="currentColor"
          fill="none"
        >
          {rows.map(
            ({ value, name }, i) =>
              value === null && (
                <rect
                  key={name}
                  x={x[i] - 60}
                  width={120}
                  height="100%"
                  stroke="none"
                  className="fill-on-ink-raised"
                />
              ),
          )}
          <path
            d={`M0 ${zero}H${WIDTH}`}
            className="text-muted"
            vectorEffect="non-scaling-stroke"
          />
          {typical !== null && (
            <path
              d={`M0 ${yOf(typical, scale)}H${WIDTH}`}
              strokeWidth="2"
              strokeDasharray="5 4"
              vectorEffect="non-scaling-stroke"
            />
          )}
          <path
            d={`M${x[current]} 0V${GROUND + 24}`}
            vectorEffect="non-scaling-stroke"
          />
          <path
            d={path}
            stroke={line.fill}
            strokeWidth="3"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        <div aria-hidden className="@container relative h-7 text-xs">
          {rows.map(({ name, label, value }, i) => (
            <span
              key={name}
              style={{ left: (x[i] / WIDTH) * 100 + "%" }}
              className={
                "absolute top-1 -translate-x-1/2 whitespace-nowrap " +
                (i === current
                  ? "font-bold underline underline-offset-4 @max-[14rem]:left-1/2!"
                  : "text-muted @max-[14rem]:hidden")
              }
            >
              {label}
              {value === null && "–"}
            </span>
          ))}
        </div>
      </div>
      {ledger}
      <ChartHelp title={line.name}>
        The purchases follow the selected period.
      </ChartHelp>
      <details className="text-sm">
        <summary className="min-h-11 cursor-pointer py-3 text-muted focus-visible:outline-2 focus-visible:outline-offset-2">
          View data
        </summary>
        <table
          aria-label={line.name + " spending"}
          className="w-full text-left tabular-nums"
        >
          <tbody>
            {rows.map((row) => (
              <tr key={row.name}>
                <th scope="row" className="py-1 font-medium">
                  {row.name} {row.status}
                </th>
                <td className="text-right">{row.text}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </>
  );
}
