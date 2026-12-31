import { useState } from "react";
import { exactMoney } from "../overview/format";
import { amountDirection } from "../transactions/transactions.format";
import {
  changes,
  magnitude,
  changeLabel,
  size,
  whole,
  type Line,
  type Period,
} from "./model";
import { useCategories } from "../category-list";
import { palette } from "../../palette";

type Selection = { selected?: string; pick: (line: Line) => void };
const pickClass =
  "rounded-xl text-left hover:bg-on-ink-control aria-expanded:bg-on-ink-raised aria-expanded:font-bold";

// Vertical coordinates are sixteenths of a rem. Each end reserves room for its label.
export function stack(lines: Line[], scale: number, room: number) {
  let height = 0,
    through = 0;
  const rows = lines.map((line) => {
    const h = size(line.amount) * scale;
    const slot = Math.max(room, h);
    const row = { line, h, y: height + (slot - h) / 2, through };
    height += slot + 4;
    through += h;
    return row;
  });
  return { rows, height: height - 4 };
}
export function ribbon(
  x: number,
  y: number,
  end: number,
  to: number,
  h: number,
) {
  const mid = (x + end) / 2;
  return `M${x} ${y} C${mid} ${y} ${mid} ${to} ${end} ${to} v${h} C${mid} ${to + h} ${mid} ${y + h} ${x} ${y + h}Z`;
}

export function Flow({
  left,
  right,
  selected,
  pick,
}: Selection & { left: Line[]; right: Line[] }) {
  const scale = 320 / (left.reduce((y, row) => y + size(row.amount), 0) || 1);
  if (!left.length && !right.length) return null;
  const sides = [stack(left, scale, 60), stack(right, scale, 48)];
  const height = Math.max(320, ...sides.map((s) => s.height));
  const mid = (height - 320) / 2;
  const columns = sides.map(({ rows, height: used }) =>
    rows.map((row) => ({ ...row, y: row.y + (height - used) / 2 })),
  );
  return (
    <section aria-label="Where the money went" className="@container">
      <div
        className="grid grid-cols-[min(26%,150px)_1fr_min(35%,218px)] text-[0.9375rem] leading-5"
        style={{ height: height / 16 + "rem" }}
      >
        {columns.map((rows, i) => (
          <div
            key={i}
            className={
              i
                ? "relative col-start-3 row-start-1"
                : "relative col-start-1 row-start-1"
            }
          >
            {rows.map(({ line, y, h }) => {
              const open = line.key === selected;
              const content = (
                <>
                  <span
                    className={
                      line.key === "net" && !i
                        ? "text-muted"
                        : i
                          ? "truncate"
                          : "line-clamp-2 text-muted"
                    }
                  >
                    {line.name}
                  </span>
                  <strong className="shrink-0 whitespace-nowrap">
                    {whole(line.amount)}
                  </strong>
                </>
              );
              const layout =
                "flex w-full min-h-[44px] flex-col justify-center " +
                (i
                  ? "px-[8px] @min-[38rem]:flex-row @min-[38rem]:items-center @min-[38rem]:justify-between @min-[38rem]:gap-2"
                  : "pr-1");
              return (
                <div
                  key={line.key}
                  className="absolute w-full -translate-y-1/2"
                  style={{ top: ((y + h / 2) / height) * 100 + "%" }}
                >
                  {line.category || line.items ? (
                    <button
                      data-line={line.key}
                      className={layout + " " + pickClass}
                      aria-expanded={open}
                      onClick={() => pick(line)}
                    >
                      {content}
                    </button>
                  ) : (
                    <div
                      className={layout}
                      style={i ? { color: line.fill } : undefined}
                    >
                      {content}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ))}
        <svg
          role="img"
          aria-label="Money in and where it went"
          className="col-start-2 row-start-1 h-full w-full min-w-0"
          viewBox={`0 0 100 ${height}`}
          preserveAspectRatio="none"
        >
          {columns.map((rows, i) =>
            rows.map(({ line, y, h, through }) => (
              <g key={line.key} fill={line.fill}>
                <path
                  d={
                    i
                      ? ribbon(48, mid + through, 98, y, h)
                      : ribbon(2, y, 45, mid + through, h)
                  }
                  opacity={
                    selected
                      ? selected === line.key
                        ? 0.85
                        : 0.16
                      : i
                        ? 0.5
                        : line.key === "net"
                          ? 0.22
                          : 0.4
                  }
                />
                <rect x={i ? 98 : 0} y={y} width={2} height={Math.max(2, h)} />
              </g>
            )),
          )}
          <rect x={45} y={mid} width={3} height={320} fill={palette.white} />
        </svg>
      </div>
      <ul className="sr-only" aria-label="Every amount">
        {[left, right].map((side, i) =>
          side
            .flatMap((row) => row.items ?? [row])
            .map((row) => (
              <li key={row.key}>
                {i ? (row.key === "net" ? "Left" : "Out") : "In"}: {row.name},{" "}
                {exactMoney(row.amount)}
              </li>
            )),
        )}
      </ul>
    </section>
  );
}

export function Compare({
  period,
  selected,
  pick,
}: Selection & { period: Period }) {
  const { lines, count } = changes(period, useCategories());
  // A bar can take an open category to a period where it would be folded.
  const [expanded, setExpanded] = useState(() =>
    lines.slice(count).some((line) => line.key === selected),
  );
  const max = lines.length ? size(lines[0].amount) : 0;
  return (
    <section aria-label="What changed">
      <ul className="-mx-[8px]">
        {lines.slice(0, expanded ? undefined : count).map((line) => {
          const direction = amountDirection(line.amount);
          const less = direction === "out";
          const width = size(line.amount)
            ? Math.max(0.8, (50 * size(line.amount)) / max)
            : 0;
          return (
            <li key={line.key}>
              <button
                data-line={line.key}
                aria-expanded={selected === line.key}
                onClick={() => pick(line)}
                aria-label={
                  line.name +
                  ", " +
                  exactMoney(magnitude(line.amount)) +
                  (direction === "none"
                    ? " the same"
                    : less
                      ? " less"
                      : " more")
                }
                className={
                  pickClass +
                  " grid min-h-13 w-full grid-cols-[min(29%,130px)_1fr_min(26%,84px)] items-center gap-2 px-[8px]"
                }
              >
                <span className="truncate">{line.name}</span>
                <span aria-hidden className="relative h-4">
                  <span className="absolute -inset-y-2 left-1/2 w-px bg-muted" />
                  <span
                    className="absolute h-4 rounded"
                    style={{
                      background: line.fill,
                      width: width + "%",
                      left: (less ? 50 - width : 50) + "%",
                    }}
                  />
                </span>
                <strong className="text-right whitespace-nowrap">
                  {changeLabel(line.amount)}
                </strong>
              </button>
            </li>
          );
        })}
      </ul>
      {!expanded && count < lines.length && (
        <button
          className="min-h-11 text-muted"
          onClick={() => setExpanded(true)}
        >
          {lines.length - count} about the same
        </button>
      )}
    </section>
  );
}
