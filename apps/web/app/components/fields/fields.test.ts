import { expect, it } from "vitest";
import { type FieldPart, drawFields } from "./fields";

function part(id: string, amount: string | null): FieldPart {
  return { id, name: id, amount, color: "green", note: (share) => share };
}

it("gives every known part its share of the width", () => {
  const { fields } = drawFields([
    part("fund", "10868.95"),
    part("bond", "2997.00"),
    part("cash", "2420.25"),
    part("note", null),
  ]);
  expect(fields.map(({ id, share }) => [id, share])).toEqual([
    ["fund", "66.7%"],
    ["bond", "18.4%"],
    ["cash", "14.9%"],
  ]);
  expect(fields[0].left).toBe(0);
  expect(fields[1].left).toBeCloseTo(0.6674, 4);
  expect(fields.reduce((sum, { width }) => sum + width, 0)).toBeCloseTo(1);
});

it("draws no zero, and names what is below zero instead of drawing it", () => {
  const drawn = drawFields([
    part("fund", "300"),
    part("empty", "0.00"),
    part("cash", "-100"),
  ]);
  expect(
    drawn.fields.map(({ id, share, width }) => [id, share, width]),
  ).toEqual([["fund", "150.0%", 1]]);
  expect(drawn.below).toEqual(["cash"]);
  expect(drawn.scale).toBe(300);
});

it("draws nothing without a total above zero", () => {
  for (const parts of [
    [],
    [part("a", null)],
    [part("a", "0")],
    [part("a", "5"), part("b", "-5")],
  ])
    expect(drawFields(parts).fields).toEqual([]);
});
