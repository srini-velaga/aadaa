/** The drawing's own units. It stretches to the size of its tile. */
export const WIDTH = 1000;
export const HEIGHT = 400;
/** The scale starts here. The ink ground below it holds the month names. */
export const GROUND = 292;

const SKY = 24;
const FIRST = 90;
const LAST = 900;
const TICKS = 3;
/** How wide a cut between two values is. */
const SLIT = 8;

type Value = number | null;
type Point = [x: number, y: number];

export interface Scale {
  /** Where the hills start. Zero, unless every value is far above or below it. */
  low: number;
  high: number;
  ticks: number[];
}

const known = (values: readonly Value[]) =>
  values.filter((value) => value !== null);

function roundStep(size: number) {
  const power = 10 ** Math.floor(Math.log10(size));
  return power * ([1, 2, 5].find((step) => step * power >= size) ?? 10);
}

/** Null when no value is known. */
export function scaleOf(
  values: readonly Value[],
  fromZero = false,
): Scale | null {
  const amounts = known(values);
  if (amounts.length === 0) return null;
  if (fromZero) amounts.push(0);
  const min = Math.min(...amounts);
  const max = Math.max(...amounts);
  const span = max - min || Math.abs(max) / 5 || 1;
  const step = roundStep(span / TICKS);
  const lowest = Math.floor((min - span / 4) / step);
  const start = min >= 0 ? Math.max(lowest, 0) : lowest;
  const high = max + (max - start * step || span) / 16;
  const ticks: number[] = [];
  for (let count = start + 1; count * step <= high; count++)
    ticks.push(count * step);
  return { low: start * step, high, ticks };
}

export interface Gap {
  /** Middle of the unknown months, for the label. */
  middle: number;
  left: number;
  right: number;
  top: number;
}

/** The part of the hills that one run of estimated values covers. */
export type Span = Pick<Gap, "middle" | "left" | "right">;

export interface Hills {
  x: number[];
  y: Value[];
  /** Filled down to the bottom, and out to the edges where the data reaches them. */
  hill: string;
  /** Lies on top of the hill, up to the first value after it that is not estimated. */
  estimate: string;
  /** Covers the known values only, with a break at every gap. */
  line: string;
  /** The same line over the estimate. */
  estimateLine: string;
  estimates: Span[];
  mist: string;
  gaps: Gap[];
}

const at = (value: number) => +value.toFixed(2);

/** Smooth lines from each point to the next, which never leave the range between them. */
function curves(points: Point[]): string[] {
  const slopes = points
    .slice(1)
    .map(([x, y], i) => (y - points[i][1]) / (x - points[i][0]));
  const tangents = points.map((_, i) => {
    const before = slopes[i - 1] ?? slopes[i] ?? 0;
    const after = slopes[i] ?? before;
    // The harmonic mean is flat at every peak and valley, so nothing overshoots.
    return before * after <= 0 ? 0 : (2 * before * after) / (before + after);
  });
  return points.slice(1).map(([x, y], i) => {
    const [fromX, fromY] = points[i];
    const third = (x - fromX) / 3;
    const controls = [
      fromX + third,
      fromY + tangents[i] * third,
      x - third,
      y - tangents[i + 1] * third,
    ];
    return `C${[...controls, x, y].map(at).join(" ")}`;
  });
}

/** Down to the bottom from a line that starts at one point and ends at another. */
function fill(path: string, left: Point, right: Point) {
  return `M${at(left[0])} ${HEIGHT} L${at(left[0])} ${left[1]} L${path} L${at(right[0])} ${right[1]} L${at(right[0])} ${HEIGHT} Z`;
}

export function yOf(value: number, { low, high }: Scale): number {
  return at(GROUND - ((value - low) / (high - low)) * (GROUND - SKY));
}

/**
 * Null values are unknown, never zero. Points are evenly spaced. No line joins a value to
 * the one before it where `cuts` says so, because the two do not compare.
 */
export function drawHills(
  values: readonly Value[],
  scale: Scale | null,
  {
    estimated = [],
    cuts = [],
  }: { estimated?: readonly boolean[]; cuts?: readonly boolean[] } = {},
): Hills {
  const last = values.length - 1;
  const step = last > 0 ? (LAST - FIRST) / last : 0;
  const x = values.map((_, i) => at(last > 0 ? FIRST + step * i : WIDTH / 2));
  const y = values.map((value) =>
    value === null || !scale ? null : yOf(value, scale),
  );
  const slit = Math.min(SLIT, step / 3) / 2;

  const hill: string[] = [];
  const line: string[] = [];
  const estimate: string[] = [];
  const estimateLine: string[] = [];
  const estimates: Span[] = [];
  const mist: string[] = [];
  const gaps: Gap[] = [];
  let start = 0;
  while (start <= last) {
    const missing = y[start] === null;
    let end = start;
    while (
      end < last &&
      (y[end + 1] === null) === missing &&
      (missing || !cuts[end + 1])
    )
      end++;
    if (missing) {
      const left = start === 0 ? 0 : x[start - 1];
      const right = end === last ? WIDTH : x[end + 1];
      const before = y[start - 1] ?? y[end + 1] ?? GROUND - 90;
      const after = y[end + 1] ?? before;
      mist.push(
        `M${left} ${HEIGHT} L${left} ${before} L${right} ${after} L${right} ${HEIGHT} Z`,
      );
      const middle = (x[start] + x[end]) / 2;
      gaps.push({ middle, left, right, top: Math.min(before, after) });
    } else {
      const points = x
        .slice(start, end + 1)
        .map((position, i): Point => [position, y[start + i]!]);
      const light = points.map((_, i) => estimated[start + i] ?? false);
      const cutBefore = start > 0 && y[start - 1] !== null;
      const cutAfter = end < last && y[end + 1] !== null;
      // Beside a cut the line stays level up to it. A single value between two gaps has
      // no line to its neighbours, so it is a short plateau.
      const alone = points.length === 1 ? (step || WIDTH / 4) / 5 : 0;
      const before = cutBefore ? step / 2 - slit : alone;
      const after = cutAfter ? step / 2 - slit : alone;
      const [firstX, firstY] = points[0];
      const [lastX, lastY] = points[points.length - 1];
      if (alone) {
        points.pop();
        light.pop();
      }
      if (before) {
        points.unshift([firstX - before, firstY]);
        light.unshift(estimated[start] ?? false);
      }
      if (after) {
        points.push([lastX + after, lastY]);
        light.push(estimated[end] ?? false);
      }
      const parts = curves(points);
      const path = (from: number, to: number) =>
        [points[from].map(at).join(" "), ...parts.slice(from, to)].join(" ");
      const final = points.length - 1;
      const reach = (i: number): Point => {
        const atStart = i === 0 && start === 0;
        const atEnd = i === final && end === last;
        return [atStart ? 0 : atEnd ? WIDTH : points[i][0], points[i][1]];
      };

      hill.push(fill(path(0, final), reach(0), reach(final)));
      const isLight = (part: number) => light[part] || light[part + 1];
      let from = 0;
      while (from < final) {
        let to = from + 1;
        while (to < final && isLight(to) === isLight(from)) to++;
        if (isLight(from)) {
          // The edge of the tile belongs to the value beside it.
          const begin = light[from] ? reach(from) : points[from];
          const stop = light[to] ? reach(to) : points[to];
          estimate.push(fill(path(from, to), begin, stop));
          estimateLine.push(`M${path(from, to)}`);
          estimates.push({
            middle: (begin[0] + stop[0]) / 2,
            left: begin[0],
            right: stop[0],
          });
        } else line.push(`M${path(from, to)}`);
        from = to;
      }
    }
    start = end + 1;
  }
  return {
    x,
    y,
    hill: hill.join(" "),
    estimate: estimate.join(" "),
    line: line.join(" "),
    estimateLine: estimateLine.join(" "),
    estimates,
    mist: mist.join(" "),
    gaps,
  };
}
