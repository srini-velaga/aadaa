import type { components } from "@finance/api-client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { NetWorth } from "./net-worth";

type Report = components["schemas"]["Overview"];
const amounts = ["19012.52", "24987.14", null, "21429.52"];
const same = { amount: "0", percent: "0.00" };
const report: Report = {
  as_of: "2026-02-01T13:25:00Z",
  currency: "USD",
  coverage: { included: 1, total: 1, unavailable: [], unsupported: [] },
  warnings: [],
  day: "2025-12-31",
  oldest_balance: "2025-12-31",
  net_worth: "21429.52",
  assets: null,
  debts: null,
  change: {
    since: "2025-08-31",
    baseline: "18000",
    amount: "3429.52",
    percent: "19.05",
  },
  interval: "month",
  history: amounts.map((amount, index) => ({
    period: `2025-${String(9 + index).padStart(2, "0")}`,
    day: `2025-${String(9 + index).padStart(2, "0")}-28`,
    amount,
    partial: false,
    change: same,
    change_to_end: same,
  })),
};
const render = (changes: Partial<Report> = {}) =>
  renderToStaticMarkup(<NetWorth report={{ ...report, ...changes }} />);
const slider = (html: string) =>
  /<div role="slider"[^>]*>/.exec(html)?.[0] ?? "";

it("says where the hills start, unless that is zero", () => {
  expect(render()).toContain("The hills start at $16K, not zero.");
  const low = report.history.map((point, i) => ({
    ...point,
    amount: String(100 * i),
  }));
  expect(render({ history: low })).not.toContain("The hills start");
});

it("labels the highest month and every gap, and draws no circles in the hills", () => {
  const html = render();
  expect(html).toContain("High $24,987.14");
  expect(html.match(/No data<\/span>/g)).toHaveLength(1);
  // Only the sun is round.
  expect(html.match(/<circle/g)).toHaveLength(1);
});

it("tells screen readers about the last month", () => {
  expect(slider(render())).toMatch(
    /aria-valuemin="1" aria-valuemax="4" aria-valuenow="4" aria-valuetext="Dec 2025: \$21,429\.52\. No figure for Nov 2025 to compare"/,
  );
});

it("does not call a new account a gain", () => {
  const none = { amount: null, percent: null };
  const history = report.history.map((point) => ({
    ...point,
    amount: "5",
    change: none,
  }));
  expect(slider(render({ history }))).toContain(
    "Not compared with Nov 2025, when other accounts counted",
  );
});

it("claims no reason when an older API sends no monthly change", () => {
  const history = report.history.map(({ period, day, partial }) => ({
    period,
    day,
    partial,
    amount: "5",
  })) as Report["history"];
  expect(slider(render({ history }))).toContain("$5.00. Change unavailable");
});

it("keeps the exact figures and the unknown month in a table", () => {
  const html = render();
  expect(html).toMatch(
    /View net worth as a table<\/summary><p[^>]*>No data for Nov 2025\./,
  );
  const table = /<table.*<\/table>/.exec(html)![0];
  expect(table).toContain("$19,012.52");
  expect(table).toContain("Unavailable");
});
