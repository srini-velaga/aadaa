import { renderToStaticMarkup } from "react-dom/server";
import { it, expect } from "vitest";
import { QuarterLabel, Decisions } from "./alerts";
import { alert as quarter } from "../../preview/card-rewards/fixtures";
import { categories } from "../../(shell)/transactions/filters";
import {
  above,
  bank,
  reached,
  pay,
  fixture,
} from "../../preview/alerts/fixtures";
import { breakdown, own } from "../../preview/cash-flow/fixtures";
import { categoryLine, opening } from "../cash-flow-view/model";
import { Panel } from "../cash-flow-view/panel";
import {
  alertText,
  destination,
  knownAlerts,
  unread,
  usualMonth,
} from "./alert-model";

it("names each alert, including unnamed banks and the owner's categories", () => {
  expect(
    knownAlerts(fixture("all")).map((a) => alertText(a, categories)),
  ).toEqual([
    "Chase needs a new sign-in",
    "Dining is $80 above usual",
    "Groceries hit its usual month",
    "Paycheck arrived",
  ]);
  expect(alertText({ ...bank, institution_name: null }, categories)).toBe(
    "A bank needs a new sign-in",
  );
  expect(alertText({ ...above, category: own.id }, [own])).toBe(
    own.label + " is $80 above usual",
  );
});
it("opens the quarter of the named card and uses the unit of its rate", () => {
  const list = { ...fixture("all"), alerts: [quarter] };
  expect(knownAlerts(list)).toEqual([quarter]);
  expect(alertText(quarter, categories)).toBe("New 5% categories Jan 1");
  expect(alertText({ ...quarter, unit: "miles" }, categories)).toBe(
    "New 5x categories Jan 1",
  );
  const markup = renderToStaticMarkup(<QuarterLabel alert={quarter} />);
  expect(markup).toContain("Quarterly Cash. Activate and add yours.");
  expect(markup).toContain("bg-mint");
  expect(markup).toContain("credit-card");
  expect(destination(quarter)).toEqual({ quarter });
});
it("keeps API order and hides unknown, read and still saving alerts", () => {
  expect(knownAlerts(fixture("unknown"))).toEqual([pay]);
  expect(
    unread([{ ...bank, read: true }, pay, above, reached], ["above"]),
  ).toEqual([pay, reached]);
  expect(unread(knownAlerts(fixture("read")), [])).toEqual([]);
});
it("chooses a bank, a category in Compare, or the month of pay", () => {
  expect(destination(bank)).toEqual({ bank: bank.connection_id });
  for (const a of [above, reached])
    expect(destination(a)).toEqual({
      compare: true,
      period: a.period,
      category: a.category,
    });
  expect(destination(pay)).toEqual({ compare: false, period: "2025-11" });
});
it("opens only what the returned months still have", () => {
  const { periods } = breakdown("normal", "month");
  const target = { compare: true, period: "2025-12", category: "dining" };
  expect(opening(periods, target, categories)).toMatchObject({
    index: 5,
    compare: true,
    panel: { name: "Dining" },
  });
  expect(
    opening(periods, { ...target, period: "2025-09" }, categories),
  ).toMatchObject({ index: 2, compare: false, panel: { name: "Dining" } });
  expect(opening(periods, { ...target, category: "gone" }, categories)).toEqual(
    { index: 5, compare: true, panel: undefined },
  );
  expect(
    opening(periods, { ...target, period: "2024-01" }, categories),
  ).toEqual({ index: 5, compare: false });
  expect(
    opening(periods, { compare: false, period: pay.period }, categories).index,
  ).toBe(4);
});
it("uses a positive usual amount only in its category and month, even after reading", () => {
  const list = knownAlerts(fixture("read"));
  expect(usualMonth(list, "month", above.period, "dining")).toBe("49.85");
  expect(usualMonth(list, "month", above.period, "groceries")).toBe("250");
  expect(usualMonth(list, "month", above.period, "housing")).toBeUndefined();
  expect(usualMonth(list, "month", "2025-11", "dining")).toBeUndefined();
  expect(usualMonth(list, "quarter", above.period, "dining")).toBeUndefined();
  expect(
    usualMonth([{ ...above, usual: "0.00" }], "month", above.period, "dining"),
  ).toBeUndefined();
});
it.each([true, false])(
  "scales the trend to include the usual line (compare %s)",
  (compare) => {
    const { periods } = breakdown("normal", "month");
    const render = (usual?: string) =>
      renderToStaticMarkup(
        <Panel
          asOf="2026-01-01"
          line={categoryLine("dining", "130", categories)}
          periods={periods}
          at={5}
          compare={compare}
          usual={usual}
          back={() => {}}
          pick={() => {}}
          jump={() => {}}
          retry={() => {}}
        />,
      );
    expect(render()).not.toContain("border-dashed");
    expect(render()).not.toContain("stroke-dasharray");
    const html = render("260.00");
    expect(html).toContain('stroke-dasharray="5 4"');
    const height = (svg: string) =>
      Number(/d="M[\d.]+ ([\d.]+) C/.exec(svg)?.[1]);
    expect(height(html)).toBeGreaterThan(height(render()));
    expect(html).toContain('aria-hidden="true">$260</span>');
    expect(html.match(/\$260\.00/g)).toHaveLength(1);
  },
);

it.each([
  ["3.00", "$3"],
  ["1.50", "$1.50"],
])("opens the payment for a rise of %s", (rise, label) => {
  const alert = {
    kind: "price_rise",
    id: "rise",
    payment_id: "stream",
    name: "Netflix",
    category: "entertainment",
    amount: "17.99",
    amount_before: "14.99",
    posted_on: "2025-12-10",
    read: false,
    rise,
  } as const;
  expect(knownAlerts({ ...fixture("none"), alerts: [alert] })).toEqual([alert]);
  expect(alertText(alert, categories)).toBe("Netflix went up by " + label);
  expect(destination(alert)).toEqual({ payment: "stream" });
});

it("keeps one fix per connection even after reading, ahead of one review link", () => {
  const html = renderToStaticMarkup(
    <Decisions
      alerts={[pay, { ...bank, read: true }, { ...bank, id: "again" }]}
      count={2}
    />,
  );
  expect(html.match(/Reconnect/g)).toHaveLength(1);
  expect(html).toMatch(/Reconnect.*transactions#review.*2 items need review/);
  expect(html).not.toContain("Paycheck");
});
it("leaves no empty strip for informational alerts or no alerts", () => {
  for (const alerts of [[], [pay, above]]) {
    expect(renderToStaticMarkup(<Decisions alerts={alerts} count={0} />)).toBe(
      "",
    );
  }
});
