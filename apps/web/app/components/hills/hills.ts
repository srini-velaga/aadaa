/** The drawing's own units. It stretches to the size of its tile. */
export const WIDTH = 1000;
export const HEIGHT = 400;
/** The scale starts here. The ink ground below it holds the month names. */
export const GROUND = 292;

const SKY = 24;
const FIRST = 90;
const LAST = 900;
const TICKS = 3;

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

export interface Hills {
  x: number[];
  y: Value[];
  /** Filled down to the bottom, and out to the edges where the data reaches them. */
  hill: string;
  /** Covers the known values only, with a break at every gap. */
  line: string;
  mist: string;
  gaps: Gap[];
}

const at = (value: number) => +value.toFixed(2);

/** A smooth line that never leaves the range between two neighbouring points. */
function curve(points: Point[]): string {
  const slopes = points
    .slice(1)
    .map(([x, y], i) => (y - points[i][1]) / (x - points[i][0]));
  const tangents = points.map((_, i) => {
    const before = slopes[i - 1] ?? slopes[i] ?? 0;
    const after = slopes[i] ?? before;
    // The harmonic mean is flat at every peak and valley, so nothing overshoots.
    return before * after <= 0 ? 0 : (2 * before * after) / (before + after);
  });
  return points.slice(1).reduce((path, [x, y], i) => {
    const [fromX, fromY] = points[i];
    const third = (x - fromX) / 3;
    const controls = [
      fromX + third,
      fromY + tangents[i] * third,
      x - third,
      y - tangents[i + 1] * third,
    ];
    return `${path} C${[...controls, x, y].map(at).join(" ")}`;
  }, points[0].map(at).join(" "));
}

export function yOf(value: number, { low, high }: Scale): number {
  return at(GROUND - ((value - low) / (high - low)) * (GROUND - SKY));
}

/** Null values are unknown, never zero. Points are evenly spaced. */
export function drawHills(
  values: readonly Value[],
  scale: Scale | null,
): Hills {
  const last = values.length - 1;
  const step = last > 0 ? (LAST - FIRST) / last : 0;
  const x = values.map((_, i) => at(last > 0 ? FIRST + step * i : WIDTH / 2));
  const y = values.map((value) =>
    value === null || !scale ? null : yOf(value, scale),
  );

  const hill: string[] = [];
  const line: string[] = [];
  const mist: string[] = [];
  const gaps: Gap[] = [];
  let start = 0;
  while (start <= last) {
    let end = start;
    while (end < last && (y[end + 1] === null) === (y[start] === null)) end++;
    if (y[start] === null) {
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
      if (points.length === 1) {
        // A single month has no line to its neighbours, so it is a short plateau.
        const [[center, top]] = points;
        const half = (step || WIDTH / 4) / 5;
        points.splice(0, 1, [center - half, top], [center + half, top]);
      }
      const path = curve(points);
      const [firstX, firstY] = points[0];
      const [lastX, lastY] = points[points.length - 1];
      const left = start === 0 ? 0 : firstX;
      const right = end === last ? WIDTH : lastX;
      line.push(`M${path}`);
      hill.push(
        `M${at(left)} ${HEIGHT} L${at(left)} ${firstY} L${path} L${at(right)} ${lastY} L${at(right)} ${HEIGHT} Z`,
      );
    }
    start = end + 1;
  }
  return {
    x,
    y,
    hill: hill.join(" "),
    line: line.join(" "),
    mist: mist.join(" "),
    gaps,
  };
}
