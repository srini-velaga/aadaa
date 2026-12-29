import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { categories } from "../../(shell)/transactions/filters";
import { breakdown, own } from "../../preview/cash-flow/fixtures";
import { CategoryList } from "../category-list";
import { Summary } from "./index";
import { flow, type Period } from "./model";
import { RankedFlow, RankedSpending } from "./ranked";

function list(period: Period) {
  return renderToStaticMarkup(
    <CategoryList value={[...categories, own]}>
      <RankedSpending period={period} pick={() => {}} />
    </CategoryList>,
  );
}

it.each(["month", "quarter", "year"] as const)(
  "ranks every %s category on the same figures as Flow",
  (interval) => {
    const period = breakdown("many", interval).periods.at(-1)!;
    const html = list(period);
    expect(html.match(/data-line=/g)).toHaveLength(period.categories.length);
    expect(html).toContain(own.label);
    expect(html).toMatch(
      /Housing.*65%.*\$1,450.00.*Groceries.*\$250.00.*Transport.*\$70.00/,
    );
  },
);

it("keeps refunds signed and selectable and drops every share", () => {
  const html = list(breakdown("refunds", "month").periods.at(-1)!);
  expect(html).toMatch(/data-line="groceries".*Groceries refunds.*-\$20.00/);
  expect(html).not.toMatch(/%<\/span>/);
});

it.each(["0", "-1"])("omits shares for a total of %s", (amount) => {
  const p = breakdown("normal", "year").periods.at(-1)!;
  expect(
    list({
      ...p,
      spending: amount,
      categories: [{ ...p.categories[0], amount }],
    }),
  ).not.toContain("%");
});

it("keeps a gap distinct from zero", () => {
  const p = breakdown("empty", "month").periods.at(-1)!;
  expect(list(p)).toContain("No transactions");
  const html = renderToStaticMarkup(
    <Summary period={p} spending={false} compare />,
  );
  expect(html.match(/Unavailable/g)).toHaveLength(3);
  expect(html).not.toContain("$0");
});

it("keeps the shortfall and exact amounts on a phone", () => {
  const p = breakdown("overspent", "month").periods.at(-1)!;
  const html = renderToStaticMarkup(
    <RankedFlow {...flow(p, categories)} pick={() => {}} />,
  );
  expect(html).toMatch(/Transport.*\$4,190.00.*More than came in.*\$3,580.00/);
});
