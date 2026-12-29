import { sharesOfTotal, toPlotNumber } from "../charts/charts-format";
import type { ChartAmount } from "../charts/charts.types";

/** Whole class names, because Tailwind only finds those. */
export const FIELD_COLORS = {
  green: { fill: "fill-hill", square: "bg-hill", text: "text-on-hill" },
  yellow: { fill: "fill-wheat", square: "bg-wheat", text: "text-night" },
  blue: { fill: "fill-lake", square: "bg-lake", text: "text-paper" },
  brown: { fill: "fill-clay", square: "bg-clay", text: "text-paper" },
  /** Everything after the first four. */
  gray: { fill: "fill-stone", square: "bg-stone", text: "text-night" },
  /** Cash, on every page. */
  ivory: { fill: "fill-cream", square: "bg-cream", text: "text-night" },
} as const;

export type FieldColor = keyof typeof FIELD_COLORS;

export interface FieldPart {
  id: string;
  name: string;
  amount: ChartAmount;
  color: FieldColor;
  /** What to say below its amount, with its share. */
  note: (share: string) => string;
}

export interface Field {
  id: string;
  name: string;
  amount: string;
  color: FieldColor;
  note: string;
  share: string;
  /** From 0, the left edge of the scene, to 1. */
  left: number;
  width: number;
}

/** Fields as wide as their shares. Parts at or below zero have no width. */
export function drawFields(parts: readonly FieldPart[]): {
  fields: Field[];
  /** Names of the parts below zero, which make the other shares larger. */
  below: string[];
  /** What the whole width stands for. */
  scale: number;
} {
  const shares = sharesOfTotal(
    parts.map(({ amount }) => amount),
    "en-US",
  );
  const values = parts.map(({ amount }) => toPlotNumber(amount) ?? 0);
  const scale = values.reduce((sum, value) => sum + Math.max(value, 0), 0);
  if (!shares) return { fields: [], below: [], scale: 0 };
  let left = 0;
  const fields = parts.flatMap(({ id, name, amount, color, note }, index) => {
    if (values[index] <= 0) return [];
    const width = values[index] / scale;
    const share = shares[index]!;
    const field = {
      id,
      name,
      amount: amount!,
      color,
      note: note(share),
      share,
      left,
      width,
    };
    left += width;
    return field;
  });
  return {
    fields,
    below: parts
      .filter((_, index) => values[index] < 0)
      .map(({ name }) => name),
    scale,
  };
}
