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
/** An account without a figure leaves the last month out of the history. */
const cut = report.history.map((point, index) =>
  index === 3 ? { ...point, amount: null, partial: true } : point,
);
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
    /aria-valuemin="1" aria-valuemax="4" aria-valuenow="4" .*aria-valuetext="Dec 2025: \$21,429\.52\. No figure for Nov 2025 to compare"/,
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

it("says when a month is partial", () => {
  const history = report.history.map((point) => ({ ...point, partial: true }));
  expect(slider(render({ history }))).toContain(
    "Dec 2025: $21,429.52 (partial). No figure",
  );
});

it("reads the last month's partial total where the hills have none", () => {
  const history = cut;
  expect(slider(render({ history }))).toContain(
    "$21,429.52 (partial). Not every account has a figure, so it is not drawn",
  );
  expect(slider(render({ history, net_worth: null }))).toContain(
    "Unavailable. No data for",
  );
});

it.each<[string, Partial<Report>, string | null]>([
  ["which has no figure", {}, null],
  ["when other accounts counted", {}, "18000"],
  ["as the total is now partial", { history: cut }, "18000"],
  ["as there is no figure now", { history: cut, net_worth: null }, "18000"],
])("says that a change is unavailable, %s", (reason, changes, baseline) => {
  const change = { ...report.change, amount: null, percent: null, baseline };
  expect(render({ ...changes, change })).toContain(
    `Change unavailable</strong> since Aug 31, 2025, ${reason}`,
  );
});

it("draws one month day by day", () => {
  const history = report.history.map((point, index) => ({
    ...point,
    period: `2025-12-0${index + 1}`,
    day: `2025-12-0${index + 1}`,
  }));
  const html = render({ interval: "day", day: "2025-12-04", history });
  expect(html).toContain('aria-label="Net worth by day"');
  expect(html).toContain("Use the arrow keys to read each day.");
  expect(html).toMatch(/>1<\/span>.*>2<\/span>.*>3<\/span>.*>4<\/span>/);
  expect(slider(html)).toContain("Dec 4, 2025: $21,429.52. ");
});

it("says that the last month is not over", () => {
  const day = "2025-12-09";
  const html = render({ day, as_of: "2025-12-31T23:00:00Z" });
  expect(slider(html)).toContain("Dec 2025: $21,429.52 so far. No figure");
  expect(html).toContain(">Dec 2025 so far</th>");
  // Read later, the balance is old and the month is over.
  expect(render({ day })).not.toContain("so far");
});

it("draws nothing when no month is known", () => {
  const history = report.history.map((point) => ({ ...point, amount: null }));
  const html = render({ history, net_worth: null });
  expect(html).not.toContain('role="slider"');
  expect(html).toContain("No net worth is known for this period yet.");
});
