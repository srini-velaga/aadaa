import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { categories } from "../../(shell)/transactions/filters";
import { breakdown, own, vendors } from "../../preview/cash-flow/fixtures";
import { Flow, Compare } from "./charts";
import { flow, categoryLine } from "./model";
import { Panel } from "./panel";

it("labels one still SVG and lists exact values even for folded rows", () => {
  const period = breakdown("many", "month").periods.at(-1)!;
  const html = renderToStaticMarkup(
    <Flow {...flow(period, [...categories, own])} pick={() => {}} />,
  );
  expect(html.match(/<svg /g)).toHaveLength(1);
  expect(html).toContain('role="img"');
  expect(html).toContain('aria-label="Every amount"');
  expect(html).toContain("In: Payroll, $2,600.00");
  expect(html).toContain("Out: Fees, $20.00");
  expect(html).toContain("Left: Kept, $370.00");
  expect(html).toContain("4 smaller");
  expect(html).not.toContain('data-line="fees"');
});

it("makes refunds selectable and leaves an income reversal still", () => {
  const period = breakdown("refunds", "month").periods.at(-1)!;
  const html = renderToStaticMarkup(
    <Flow {...flow(period, categories)} selected="groceries" pick={() => {}} />,
  );
  expect(html).toMatch(
    /<button data-line="groceries"[^>]*aria-expanded="true".*Groceries refunds/,
  );
  expect(html).toContain("Bonus taken back");
  expect(html).not.toContain('data-line="source');
});

it("names exact changes in both directions", () => {
  const period = breakdown("normal", "month").periods.at(-1)!;
  const html = renderToStaticMarkup(
    <Compare period={period} pick={() => {}} />,
  );
  expect(html).toContain('aria-label="Transport, $10.00 more"');
  expect(html).toContain('aria-label="Groceries, $20.00 less"');
  expect(html).toContain("5 about the same");
});

it("keeps missing months and a missing comparison separate from zero", () => {
  const { periods } = breakdown("first", "month");
  const html = renderToStaticMarkup(
    <Panel
      asOf="2026-01-01"
      periods={periods}
      at={5}
      line={categoryLine("transport", "70", categories)}
      comparable
      compare={false}
      answer={vendors("first", "2025-12", "transport")}
      back={() => {}}
      pick={() => {}}
      jump={() => {}}
      retry={() => {}}
    />,
  );
  expect(html).toMatch(/August 2025.*?No transactions/);
  expect(html).toMatch(/November 2025.*?\$60.00/);
  expect(html).not.toContain("in November");
  expect(html).toContain("City Gas");
});

it("shows the selected category month, exact change and ledger count together", () => {
  const { periods } = breakdown("normal", "month");
  const row = periods[5].categories.find((c) => c.category === "groceries")!;
  Object.assign(row, { amount: "264", before: "240", change: "24" });
  const html = renderToStaticMarkup(
    <Panel
      asOf="2026-01-01"
      periods={periods}
      at={5}
      line={categoryLine("groceries", "264", categories)}
      comparable
      compare={false}
      answer={vendors("normal", "2025-12", "groceries")}
      back={() => {}}
      pick={() => {}}
      jump={() => {}}
      retry={() => {}}
    />,
  );
  expect(html).toContain("+$24.00 · 10% above November");
  expect(html).toContain("View 1 purchase");
  expect(html).toContain("View data");
});

it("plots refunds below zero, breaks at unknown months and keeps private links clean", () => {
  const { periods, as_of } = breakdown("refunds", "month");
  const render = (at: number) =>
    renderToStaticMarkup(
      <Panel
        periods={periods}
        asOf={as_of}
        end={5}
        at={at}
        line={categoryLine("groceries", "-20", categories)}
        comparable
        compare={false}
        onOpen={() => {}}
        back={() => {}}
        pick={() => {}}
        jump={() => {}}
        retry={() => {}}
      />,
    );
  const html = render(5);
  expect(html).toContain('href="/transactions"');
  expect(html).toContain("-$20.00");
  const zero = Number(/d="M0 ([\d.]+)H/.exec(html)?.[1]);
  const path = /d="(M[^"]+)" stroke="#/.exec(html)?.[1] ?? "";
  expect(path.match(/M/g)).toHaveLength(2);
  expect(Number(path.split(" ").at(-1))).toBeGreaterThan(zero);
  expect(render(1)).not.toContain('href="/transactions"');
});
