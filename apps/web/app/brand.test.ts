import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";
import { buildCashFlowView } from "./components/charts/charts-views";
import { syntheticCashFlow } from "./components/charts/charts.fixtures";
import { FIELD_COLORS } from "./components/fields/fields";
import { darkPalette, palette } from "./palette";

const appearances = [
  ["light", palette],
  ["dark", darkPalette],
] as const;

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
it("reserves mint for backgrounds, landscape hills and what is on ink", () => {
  // The tokens that say “on ink” are only for dark surfaces.
  const allowed = new Set(["bg-mint", "on-ink-mint", "text-on-ink-mint"]);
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
      utilities.some((name) => !allowed.has(name)) ||
      (!onInk && /\bpalette\.mint\b/.test(remaining))
    );
  });
  expect(forbidden).toEqual([]);
});
it("names the product aadaa", () => {
  expect(read("app/layout.tsx")).toMatch(/title:\s*"aadaa"/);
});
it("removes the former name throughout the web app", () => {
  const oldName = new RegExp("(?<!port)fo" + "lio", "i");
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
it("matches every color that changes in the dark to the runtime palette", () => {
  const pairs = [
    ...read("app/globals.css").matchAll(
      /--color-([\w-]+):\s*light-dark\((#\w+), (#\w+)\);/g,
    ),
  ];
  const names = Object.keys(palette) as (keyof typeof palette)[];
  expect(pairs.map(([, name]) => name).sort()).toEqual(
    names.filter((name) => palette[name] !== darkPalette[name]).sort(),
  );
  for (const [, name, light, dark] of pairs)
    expect([light, dark], name).toEqual([
      palette[name as keyof typeof palette],
      darkPalette[name as keyof typeof palette],
    ]);
});
it("draws the wordmark of the brand kit", () => {
  const letters = [
    ...read("public/aadaa-ink.svg").matchAll(/ d="([^"]+)"/g),
  ].map(([, path]) => path);
  expect(letters).toHaveLength(5);
  const source = read("app/components/wordmark.tsx");
  for (const letter of letters) expect(source).toContain(letter);
});

function channels(hex: string) {
  return [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
}
function linear(values: number[]) {
  return values.map((v) =>
    v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
  );
}
function luminance(values: number[]) {
  const [r, g, b] = linear(values);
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
it.each(appearances)(
  "keeps text and placeholders at 4.5:1 including disabled text in %s",
  (_, p) => {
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
    expect(contrast(p["on-ink-muted"], p.night)).toBeGreaterThanOrEqual(4.5);
    for (const fill of [p.action, p.warning, p.ink, p.muted]) {
      for (const label of [p.white, p.ivory])
        expect(contrast(label, fill)).toBeGreaterThanOrEqual(4.5);
    }
  },
);
it.each(appearances)(
  "keeps the category axis, controls and focus rings at 3:1 in %s",
  (_, p) => {
    const view = buildCashFlowView(syntheticCashFlow, "en-US");
    expect(view?.option.xAxis).toMatchObject({
      type: "category",
      axisLine: { lineStyle: { color: p["on-ink-muted"], opacity: 1 } },
    });
    expect(contrast(p["on-ink-muted"], p.night)).toBeGreaterThanOrEqual(3);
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
  },
);
// Full-severity Machado matrices in linear RGB. Grayscale preserves luminance.
const simulations = {
  grayscale: [
    [0.2126, 0.7152, 0.0722],
    [0.2126, 0.7152, 0.0722],
    [0.2126, 0.7152, 0.0722],
  ],
  protanopia: [
    [0.152286, 1.052583, -0.204868],
    [0.114503, 0.786281, 0.099216],
    [-0.003882, -0.048116, 1.051998],
  ],
  deuteranopia: [
    [0.367322, 0.860646, -0.227968],
    [0.280085, 0.672501, 0.047413],
    [-0.01182, 0.04294, 0.968881],
  ],
  tritanopia: [
    [1.255528, -0.076749, -0.178779],
    [-0.078411, 0.930809, 0.147602],
    [0.004733, 0.691367, 0.3039],
  ],
};
function simulatedLightness(hex: string, matrix: number[][]) {
  const rgb = linear(channels(hex));
  const [r, g, b] = matrix.map((row) =>
    Math.min(
      1,
      Math.max(
        0,
        row.reduce((sum, weight, i) => sum + weight * rgb[i], 0),
      ),
    ),
  );
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

it.each(
  appearances.flatMap(([appearance, p]) =>
    (
      [
        "housing",
        "transport",
        "groceries",
        "utilities",
        "dining",
        "health",
        "shopping",
        "other",
      ] as const
    ).map((name) => [name, appearance, p] as const),
  ),
)("keeps the %s colors readable in %s", (name, _, palette) => {
  const text = palette[`${name}-text`];
  expect(
    contrast(palette[`on-ink-${name}`], palette["on-ink-panel"], 0.7),
  ).toBeGreaterThanOrEqual(3);
  for (const surface of [
    palette.night,
    palette["on-ink-panel"],
    palette["on-ink-raised"],
    palette["on-ink-control"],
  ]) {
    expect(contrast(palette[`on-ink-${name}`], surface)).toBeGreaterThanOrEqual(
      3,
    );
    for (const label of [palette.paper, palette["on-ink-muted"]])
      expect(contrast(label, surface)).toBeGreaterThanOrEqual(4.5);
  }
  const tint = palette[`${name}-tint`];
  expect(contrast(text, tint)).toBeGreaterThanOrEqual(4.5);
  for (const [vision, matrix] of Object.entries(simulations)) {
    const [low, high] = [tint, text]
      .map((color) => simulatedLightness(color, matrix) + 0.05)
      .sort((a, b) => a - b);
    const ratio = high / low;
    expect(ratio, vision).toBeGreaterThanOrEqual(4.5);
  }
  expect(contrast(palette[name], palette.white)).toBeGreaterThanOrEqual(3);
});
it.each(appearances)(
  "keeps the names and shares on the fields at 4.5:1 in %s",
  (_, p) => {
    for (const { square, text } of Object.values(FIELD_COLORS)) {
      const fill = p[square.replace("bg-", "") as keyof typeof p];
      const label = p[text.replace("text-", "") as keyof typeof p];
      expect(contrast(label, fill), square).toBeGreaterThanOrEqual(4.5);
      // A field beside the one that is picked, behind a quarter of night.
      expect(contrast(label, over(p.night, fill, 0.25))).toBeGreaterThanOrEqual(
        4.5,
      );
    }
  },
);
it.each(appearances)("keeps mint text on ink at 4.5:1 in %s", (_, p) => {
  for (const surface of [p.night, p["on-ink-panel"], p["on-ink-raised"]])
    expect(contrast(p["on-ink-mint"], surface)).toBeGreaterThanOrEqual(4.5);
});
it.each(appearances)(
  "keeps the marks of the scenes and the ink tile at 3:1 in %s",
  (_, p) => {
    for (const [mark, surface] of [
      [p.hill, p.mint],
      [p.hill, p.mist],
      [p.estimate, p.mint],
      [p.ink, p.mint],
      [p.dusk, p.peach],
      [p["on-ink-mint"], p.night],
      [p["on-ink-spending"], p.night],
    ])
      expect(contrast(mark, surface)).toBeGreaterThanOrEqual(3);
  },
);
