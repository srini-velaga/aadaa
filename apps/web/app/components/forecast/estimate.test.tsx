import { renderToStaticMarkup as render } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { forecast } from "../../preview/looking-ahead/fixtures";
import { explained } from "../overview/expected-detail";
import type { Ahead } from "../overview/payments";
import type { Paydays } from "../paydays/draft";
import { Estimate } from "./estimate";

function tile(
  { ahead, recurring }: ReturnType<typeof forecast>,
  income?: Partial<Paydays>,
) {
  return render(
    <Estimate
      ahead={ahead}
      bills={recurring.payments.length > 0}
      income={income as Paydays}
      loadMonth={vi.fn()}
    />,
  );
}
const pay = (amount: string, changes = {}, state = "expected") =>
  ({
    next_month: {
      month: "2026-01-01",
      amount,
      about: false,
      days: ["x"],
      ...changes,
    },
    paydays: [{ state }],
  }) as unknown as Partial<Paydays>;
// What an API without the months and the payments behind the parts answers.
function older(parts: { total: string; recurring: string; other: string }) {
  return parts as NonNullable<Ahead["expected"]>;
}

it("shows whole dollars with the bills and the rest apart", () => {
  const html = tile(forecast());
  expect(html).toMatch(
    /Estimated January costs.*\$2,563<.*January 2026 · Based on past spending.*Scheduled bills.*\$1,620<.*Other spending.*About \$943</,
  );
  expect(html.match(/flex-grow:/g)).toHaveLength(2);
  expect(html).not.toMatch(/Expected income|difference/);
});
it("has no bar for one part, and says which bills are missing", () => {
  const data = forecast("none");
  const html = tile(data);
  expect(html).toContain("No scheduled bills identified yet.");
  expect(html).toContain("See past months");
  expect(html).not.toMatch(/flex-grow:|Scheduled bills</);
  // Bills are known, but none of them is due in that month.
  data.recurring = forecast().recurring;
  expect(tile(data)).toContain("No bills are due in January.");
  data.ahead.expected = older({ total: "100", recurring: "115", other: "-15" });
  const negative = tile(data);
  expect(negative).toContain("-$15");
  expect(negative).not.toContain("flex-grow:");
  data.ahead.expected = older({ total: "0.25", recurring: "0.25", other: "0" });
  expect(tile(data)).not.toMatch(/Other spending|flex-grow:/);
});
it("adds confirmed pay of that month and what is left of it", () => {
  const html = tile(forecast(), pay("4800.00"));
  expect(html).toMatch(
    /Expected income.*\$4,800<.*Estimated difference.*\+\$2,237</,
  );
  expect(tile(forecast(), pay("1000.00"))).toMatch(/difference.*>-\$1,563</);
  expect(tile(forecast(), pay("4800.00", { about: true }))).toMatch(
    /Expected income.*About \$4,800</,
  );
});
it("takes no pay that is unknown, of another month or not whole", () => {
  for (const income of [
    pay("0", { days: [] }),
    pay("4800.00", { month: "2026-02-01" }),
    // An older API.
    { paydays: [] },
  ])
    expect(tile(forecast(), income)).not.toMatch(/Expected income|difference/);
  // A payday that did not come is not in the sum, so nothing follows from it.
  const stopped = tile(forecast(), pay("4800.00", {}, "stopped"));
  expect(stopped).toContain("Expected income");
  expect(stopped).not.toContain("difference");
});
it("keeps the summary and says so when the details are missing", () => {
  const data = forecast();
  data.ahead.expected = older({
    total: "2563.00",
    recurring: "1620.00",
    other: "943.00",
  });
  const html = tile(data);
  expect(html).toContain("Details aren’t available right now.");
  expect(html).toMatch(/\$2,563<.*Scheduled bills.*\$1,620</);
  expect(html).not.toContain("<button");
});
it("shows cents when whole dollars would not add up", () => {
  const data = forecast();
  data.ahead.expected = older({
    total: "3.00",
    recurring: "1.50",
    other: "1.50",
  });
  expect(tile(data)).toMatch(/\$3\.00<.*\$1\.50<.*\$1\.50</);
});
it("explains only parts that add up to the estimate", () => {
  const expected = forecast().ahead.expected!;
  expect(explained(expected)?.due).toHaveLength(4);
  expect(explained({ ...expected, recurring: "1.00" })).toBeNull();
  expect(explained({ ...expected, other: "944.00" })).toBeNull();
  // Halfway between two months can be half a cent, which is rounded.
  const months = expected.months.slice(0, 2).map((m, i) => ({
    ...m,
    middle: true,
    amount: i ? "10.00" : "10.01",
    categories: [{ category: null, amount: i ? "10.00" : "10.01" }],
  }));
  const half = {
    ...expected,
    due: [],
    recurring: "0",
    other: "10.01",
    total: "10.01",
  };
  expect(explained({ ...half, months })).not.toBeNull();
});
it("gives no figure while there is too little history", () => {
  const data = forecast("new");
  const html = tile(data, pay("4800.00"));
  expect(html).toContain(
    "There isn’t enough spending history to estimate January yet.",
  );
  expect(html).toContain("It can be ready in February.");
  expect(html).not.toMatch(/\$|bg-mint/);
  data.ahead.ready_in = null;
  expect(tile(data)).not.toContain("ready in");
});
