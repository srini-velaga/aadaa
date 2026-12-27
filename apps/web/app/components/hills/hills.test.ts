import { expect, it } from "vitest";
import { drawHills, GROUND, HEIGHT, scaleOf, WIDTH, yOf } from "./hills";

type Points = [number, number][];
/** Points along every curve of a path, one list for each unbroken piece. */
function trace(path: string): Points[] {
  return path
    .split("M")
    .filter(Boolean)
    .map((piece) => {
      const [first, ...curves] = piece
        .split("C")
        .map((part) => part.trim().split(" ").map(Number));
      let [x, y] = first;
      const points: Points = [[x, y]];
      for (const [x1, y1, x2, y2, endX, endY] of curves) {
        for (let t = 0.05; t < 1.001; t += 0.05) {
          const mix = (a: number, b: number, c: number, d: number) =>
            (1 - t) ** 3 * a +
            3 * (1 - t) ** 2 * t * b +
            3 * (1 - t) * t ** 2 * c +
            t ** 3 * d;
          points.push([mix(x, x1, x2, endX), mix(y, y1, y2, endY)]);
        }
        [x, y] = [endX, endY];
      }
      return points;
    });
}
const draw = (values: (number | null)[]) => drawHills(values, scaleOf(values));

it.each([
  [[19012, 19309, 19139, 19614, 20819, 24987, 21429, 21429]],
  [[0, 100, 0, 0, 1000, 1, 2]],
  [[-500, 200, -4000, -3999]],
])("never leaves the range between two months for %j", (values) => {
  const { x, y, line } = draw(values);
  const [points] = trace(line);
  for (const [px, py] of points) {
    const right = Math.max(
      1,
      x.findIndex((edge) => edge >= px - 0.01),
    );
    const [a, b] = [y[right - 1]!, y[right]!];
    expect(py).toBeGreaterThanOrEqual(Math.min(a, b) - 0.02);
    expect(py).toBeLessThanOrEqual(Math.max(a, b) + 0.02);
  }
});

it("puts every month at its own height", () => {
  const values = [100, 400, 250];
  const scale = scaleOf(values)!;
  const { x, y, line } = drawHills(values, scale);
  expect(y).toEqual(values.map((value) => yOf(value, scale)));
  for (const [i, position] of x.entries())
    expect(line).toContain(`${position} ${y[i]}`);
});

it.each([
  ["start", [null, null, 5, 6], 1],
  ["middle", [5, null, null, 6], 2],
  ["end", [5, 6, null], 1],
  ["start and end", [null, 5, 6, null], 1],
])("draws no line across a gap at the %s", (_, values, pieces) => {
  const { x, line, gaps, mist } = draw(values);
  const drawn = trace(line);
  expect(drawn).toHaveLength(pieces);
  values.forEach((value, i) => {
    const covered = drawn.some(
      (points) =>
        points[0][0] <= x[i] && points[points.length - 1][0] >= x[i] - 0.01,
    );
    expect(covered).toBe(value !== null);
  });
  const unknown = x.filter((_, i) => values[i] === null);
  for (const position of unknown)
    expect(gaps.some((g) => g.left <= position && position <= g.right)).toBe(
      true,
    );
  expect(mist.match(/M/g)).toHaveLength(gaps.length);
});

it("reaches the edges of the tile only where the data does", () => {
  expect(draw([5, 6]).hill).toMatch(/^M0 .* L1000 [\d.]+ L1000 400 Z$/);
  const { hill, x } = draw([null, 5, 6, null]);
  expect(hill.startsWith(`M${x[1]} ${HEIGHT}`)).toBe(true);
  expect(hill.endsWith(`L${x[2]} ${HEIGHT} Z`)).toBe(true);
});

it("shows a month that stands alone between two gaps", () => {
  const { x, line } = draw([null, 5, null]);
  const [[start], end] = [trace(line)[0], trace(line)[0].at(-1)!];
  expect(start[0]).toBeLessThan(x[1]);
  expect(end[0]).toBeGreaterThan(x[1]);
  expect(start[1]).toBe(end[1]);
});

it("covers the whole tile when nothing is known", () => {
  const { gaps, hill, line } = draw([null, null]);
  expect(gaps).toMatchObject([{ left: 0, right: WIDTH }]);
  expect(hill + line).toBe("");
  expect(scaleOf([null])).toBeNull();
});

it("starts at zero for amounts that add up", () => {
  expect(scaleOf([19012, 24987], true)!.low).toBe(0);
});

it("starts above zero only when every month is far from it", () => {
  expect(scaleOf([19012, 24987])).toMatchObject({
    low: 16000,
    ticks: [18000, 20000, 22000, 24000],
  });
  expect(scaleOf([100, 1000])!.low).toBe(0);
  expect(scaleOf([0, 0])!.low).toBe(0);
});

it.each([[[0]], [[500]], [[500, 500, 500]], [[-500, -500]], [[-20, 30]]])(
  "keeps every height between the ground and the sky for %j",
  (values) => {
    const scale = scaleOf(values)!;
    for (const y of drawHills(values, scale).y) {
      expect(y).toBeGreaterThan(0);
      expect(y).toBeLessThanOrEqual(GROUND);
    }
    if (values.some((value) => value < 0))
      expect(scale.low).toBeLessThan(Math.min(...values));
  },
);

it("lays the estimate on top of the hills, up to the first reported month", () => {
  const values = [100, 400, 250, 300];
  const scale = scaleOf(values);
  const plain = drawHills(values, scale);
  expect([plain.estimate, plain.estimateLine]).toEqual(["", ""]);
  const drawn = drawHills(values, scale, {
    estimated: [true, true, false, false],
  });
  expect(drawn.hill).toBe(plain.hill);
  const { x, y, estimate, estimates, estimateLine, line } = drawn;
  expect(estimate).toMatch(/^M0 400 /);
  expect(estimate).toMatch(new RegExp(` L${x[2]} ${y[2]} L${x[2]} 400 Z$`));
  expect(estimates).toEqual([{ left: 0, right: x[2], middle: x[2] / 2 }]);
  // One line in two pieces, which meet at that month.
  const whole = trace(plain.line)[0];
  const pieces = [trace(estimateLine)[0], trace(line)[0]];
  const joined = [...pieces[0], ...pieces[1].slice(1)];
  expect(joined).toHaveLength(whole.length);
  for (const [i, [px, py]] of whole.entries()) {
    expect(joined[i][0]).toBeCloseTo(px);
    expect(joined[i][1]).toBeCloseTo(py);
  }
});

it("leaves the edge of the tile to the month beside it", () => {
  const values = [100, 400, 250];
  const { x, estimate, hill } = drawHills(values, scaleOf(values), {
    estimated: [true, true, false],
  });
  expect(estimate).toContain(`L${x[2]} ${HEIGHT} Z`);
  expect(hill).toContain(`L${WIDTH} ${HEIGHT} Z`);
  const all = drawHills([5], scaleOf([5]), { estimated: [true] });
  expect(all.estimates).toMatchObject([{ left: 0, right: WIDTH }]);
  expect(all.estimate).toBe(all.hill);
});

it("joins no line across a cut, and leaves only a narrow slit there", () => {
  const values = [100, 120, 900, 950, null, 800];
  const { x, y, line, hill, gaps } = drawHills(values, scaleOf(values), {
    cuts: [true, false, true, false, false, true],
  });
  const pieces = trace(line);
  expect(pieces).toHaveLength(3);
  const [before, after] = [pieces[0].at(-1)!, pieces[1][0]];
  expect(before[1]).toBe(y[1]);
  expect(after[1]).toBe(y[2]);
  expect(before[0]).toBeGreaterThan(x[1]);
  expect(after[0] - before[0]).toBeCloseTo(8);
  expect(hill.match(/M/g)).toHaveLength(3);
  // A gap already parts its two sides.
  expect(gaps).toHaveLength(1);
});

it("cuts around a month that compares with neither side", () => {
  const values = [100, 500, 900];
  const { line, estimates } = drawHills(values, scaleOf(values), {
    estimated: [true, true, true],
    cuts: [false, true, true],
  });
  expect(line).toBe("");
  expect(estimates).toHaveLength(3);
});
