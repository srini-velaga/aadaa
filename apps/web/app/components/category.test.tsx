import type { components } from "@finance/api-client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { categories } from "../(shell)/transactions/filters";
import { CategoryIcon, categoryColor, fills } from "./category";

type Category = components["schemas"]["Category"];
const icon = (category: Category | null) =>
  renderToStaticMarkup(<CategoryIcon category={category} />);
const drawing = (html: string) => /<svg.*<\/svg>/.exec(html)?.[0];

it("gives every category its own icon, hidden because the name stands beside it", () => {
  const drawings = [null, ...categories.map(({ id }) => id)].map((id) => {
    const html = icon(id);
    expect(html).toMatch(/^<span aria-hidden="true"/);
    return drawing(html);
  });
  expect(drawings).not.toContain(undefined);
  expect(new Set(drawings).size).toBe(drawings.length);
});

it("keeps seven categories in their own color and every other one gray", () => {
  const colors = Object.fromEntries(
    categories.map(({ id }) => [id, categoryColor(id)]),
  );
  expect(colors).toMatchObject({
    housing: "housing",
    transport: "transport",
    groceries: "groceries",
    utilities: "utilities",
    dining: "dining",
    health: "health",
    shopping: "shopping",
  });
  const rest = Object.entries(colors).filter(([id, color]) => id !== color);
  expect(rest.length).toBe(categories.length - 8);
  for (const [, color] of rest) expect(color).toBe("other");
  expect(categoryColor(null)).toBe("other");
});

it.each(["shopping", "health"] as const)(
  "uses the same %s key for the tile and chart",
  (name) => {
    expect(icon(name)).toContain(`bg-${name}-tint text-${name}-text`);
    expect(fills[categoryColor(name)]).toBe(`bg-${name}`);
  },
);
it("shows the first letter of an own category", () => {
  const icon = (label: string) =>
    renderToStaticMarkup(
      <CategoryIcon
        category="own"
        categories={[{ id: "own", label, spending: true, own: "spending" }]}
      />,
    );
  expect(icon("pets")).toContain(">P<");
  expect(icon("👩‍🌾 Garden")).toContain(">👩‍🌾<");
  expect(icon("élan")).toContain(">É<");
  // An ID without a name has no letter to show.
  expect(
    renderToStaticMarkup(<CategoryIcon category="own" categories={[]} />),
  ).toContain("<svg");
});
