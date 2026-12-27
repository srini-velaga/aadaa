import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";
import { buildCashFlowView } from "./components/charts/charts-views";
import { syntheticCashFlow } from "./components/charts/charts.fixtures";
import { FIELD_COLORS } from "./components/fields/fields";
import { palette } from "./palette";

const generated = new Set([
  "node_modules",
  ".next",
  "coverage",
  "__pycache__",
  ".turbo",
]);

function files(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory())
      return dir === "." && generated.has(entry.name) ? [] : files(path);
    return entry.isFile() ? [path] : [];
  });
}
const read = (path: string) => readFileSync(path, "utf8");
const sources = files("app").filter(
  (path) => /\.tsx?$/.test(path) && path !== join("app", "palette.ts"),
);

function hasColor(source: string) {
  return /(?<!&)#(?:[\da-f]{3,4}|[\da-f]{6}|[\da-f]{8})(?![\w-])|\b(?:rgba?|hsla?)\s*\(/i.test(
    source,
  );
}
it("detects planted colors including Tailwind modifiers and ignores links and entities", () => {
  for (const value of ["abc", "abcd", "163e34", "ABCDEF99"]) {
    const literal = "#" + value;
    for (const sample of [
      literal,
      "text-[" + literal + "]",
      "border-[" + literal + "]/20",
    ])
      expect(hasColor(sample)).toBe(true);
  }
  for (const fn of ["rgb", "rgba", "hsl"])
    expect(hasColor(fn + "(0,0,0)")).toBe(true);
  expect(hasColor("#main-content &#123; &#xabc;")).toBe(false);
});
it("keeps literal colors out of app sources including tests", () => {
  expect(sources.filter((path) => hasColor(read(path)))).toEqual([]);
});
it("reserves mint for backgrounds, landscape hills and marks on ink", () => {
  const landscapes = new Set([
    join("app", "preview", "auth", "preview-client.tsx"),
  ]);
  const forbidden = sources.filter((path) => {
    const source = read(path);
    const hill = /<path\s+className="fill[-]mint"/;
    const remaining = landscapes.has(path) ? source.replace(hill, "") : source;
    // Cash flow is drawn on ink, where mint has enough contrast.
    const onInk =
      path === join("app", "components", "charts", "charts-views.ts") ||
      path === join("app", "components", "cash-flow-view", "model.ts");
    const utilities = remaining.match(/[\w-]+-mint\b/g) ?? [];
    return (
      utilities.some((name) => name !== "bg-mint") ||
      (!onInk && /\bpalette\.mint\b/.test(remaining))
    );
  });
  expect(forbidden).toEqual([]);
});
it("names the product aadaa", () => {
  expect(read("app/layout.tsx")).toMatch(/title:\s*"aadaa"/);
});
it("removes the former name throughout the web app", () => {
  const oldName = new RegExp("fo" + "lio", "i");
  expect(
    files(".").filter(
      (path) =>
        !/\.(tsbuildinfo|pyc|png|ico)$/.test(path) && oldName.test(read(path)),
    ),
  ).toEqual([]);
});
it("matches the entire Tailwind theme to the runtime palette", () => {
  const theme =
    read("app/globals.css").match(/@theme\s*\{([^}]*)\}/)?.[1] ?? "";
  const colors = [...theme.matchAll(/--color-([\w-]+):\s*([^;]+);/g)].map(
    ([, key, value]) => [key, value.toLowerCase()],
  );
  expect(colors).toHaveLength(Object.keys(palette).length);
  expect(Object.fromEntries(colors)).toEqual(palette);
});

function channels(hex: string) {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
}
function luminance(values: number[]) {
  const [r, g, b] = values.map((v) =>
    v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
  );
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(front: string, back: string, alpha = 1) {
  const bg = channels(back);
  const a = luminance(
    channels(front).map((v, i) => v * alpha + bg[i] * (1 - alpha)),
  );
  const b = luminance(bg);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}
function over(front: string, back: string, alpha: number) {
  const below = channels(back);
  const mixed = channels(front).map((v, i) =>
    Math.round((v * alpha + below[i] * (1 - alpha)) * 255)
      .toString(16)
      .padStart(2, "0"),
  );
  return "#" + mixed.join("");
}
it("keeps text and placeholders at 4.5:1 including disabled text", () => {
  const p = palette;
  const disabledOpacity = 65;
  const translucentText = sources.flatMap(
    (path) => read(path).match(/\btext-[\w-]+\/\d+/g) ?? [],
  );
  expect(new Set(translucentText)).toEqual(
    new Set(["text-ink/" + disabledOpacity]),
  );
  for (const surface of [
    p.white,
    p.ivory,
    p.page,
    p.soft,
    p.caution,
    p.danger,
  ]) {
    for (const text of [p.ink, p.muted, p.action, p.warning, p.error]) {
      expect(
        contrast(text, surface),
        text + " on " + surface,
      ).toBeGreaterThanOrEqual(4.5);
    }
    expect(
      contrast(p.ink, surface, disabledOpacity / 100),
    ).toBeGreaterThanOrEqual(4.5);
  }
  for (const scene of [p.mint, p.peach, p.mist])
    expect(contrast(p.ink, scene)).toBeGreaterThanOrEqual(4.5);
  expect(contrast(p["on-ink-muted"], p.ink)).toBeGreaterThanOrEqual(4.5);
  for (const fill of [p.action, p.warning, p.ink, p.muted]) {
    for (const label of [p.white, p.ivory])
      expect(contrast(label, fill)).toBeGreaterThanOrEqual(4.5);
  }
});
it("keeps the category axis, controls and focus rings at 3:1", () => {
  const p = palette;
  const view = buildCashFlowView(syntheticCashFlow, "en-US");
  expect(view?.option.xAxis).toMatchObject({
    type: "category",
    axisLine: { lineStyle: { color: p["on-ink-muted"], opacity: 1 } },
  });
  expect(contrast(p["on-ink-muted"], p.ink)).toBeGreaterThanOrEqual(3);
  expect(contrast(p.muted, p.white)).toBeGreaterThanOrEqual(3);
  for (const surface of [
    p.white,
    p.ivory,
    p.page,
    p.soft,
    p.caution,
    p.danger,
    p.mint,
  ]) {
    for (const edge of [p.action, p.muted, p.ink, p.warning, p.error])
      expect(contrast(edge, surface)).toBeGreaterThanOrEqual(3);
  }
});
it.each([
  "housing",
  "transport",
  "groceries",
  "utilities",
  "dining",
  "other",
] as const)("keeps the %s colors readable", (name) => {
  const text = palette[`${name}-text`];
  expect(
    contrast(palette[`on-ink-${name}`], palette["on-ink-panel"], 0.7),
  ).toBeGreaterThanOrEqual(3);
  for (const surface of [
    palette.ink,
    palette["on-ink-panel"],
    palette["on-ink-raised"],
    palette["on-ink-control"],
  ]) {
    expect(contrast(palette[`on-ink-${name}`], surface)).toBeGreaterThanOrEqual(
      3,
    );
    for (const label of [palette.white, palette["on-ink-muted"]])
      expect(contrast(label, surface)).toBeGreaterThanOrEqual(4.5);
  }
  expect(contrast(text, palette[`${name}-tint`])).toBeGreaterThanOrEqual(4.5);
  expect(contrast(palette[name], palette.white)).toBeGreaterThanOrEqual(3);
});
it("keeps the names and shares on the fields at 4.5:1", () => {
  const p = palette;
  for (const { square, text } of Object.values(FIELD_COLORS)) {
    const fill = p[square.replace("bg-", "") as keyof typeof p];
    const label = p[text.replace("text-", "") as keyof typeof p];
    expect(contrast(label, fill), square).toBeGreaterThanOrEqual(4.5);
    // A field beside the one that is picked, behind a quarter of ink.
    expect(contrast(label, over(p.ink, fill, 0.25))).toBeGreaterThanOrEqual(
      4.5,
    );
  }
});
it("keeps the marks of the scenes and the ink tile at 3:1", () => {
  const p = palette;
  for (const [mark, surface] of [
    [p.action, p.mint],
    [p.action, p.mist],
    [p.estimate, p.mint],
    [p.ink, p.peach],
    [p.mint, p.ink],
    [p["on-ink-spending"], p.ink],
  ])
    expect(contrast(mark, surface)).toBeGreaterThanOrEqual(3);
});
