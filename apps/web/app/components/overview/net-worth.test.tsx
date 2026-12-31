import type { components } from "@finance/api-client";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { Balances } from "./balances";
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
  estimated_history: null,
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
  index === 3
    ? { ...point, amount: null, partial: true }
    : { ...point, amount: point.amount ?? "21000" },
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

it("breaks the line where other accounts counted, also between reported days", () => {
  const history = report.history.map((point, index) => ({
    ...point,
    amount: "5",
    change: index === 2 ? { amount: null, percent: null } : same,
  }));
  const line = /data-part="line" d="([^"]*)"/.exec(render({ history }))![1];
  expect(line.match(/M/g)).toHaveLength(2);
});

it("keeps the total, and claims no change between different accounts", () => {
  const none = { amount: null, percent: null };
  const history = report.history.map((point, index) => ({
    ...point,
    amount: "5",
    change: none,
    change_to_end: index < 3 ? none : { amount: "0", percent: "0.00" },
  }));
  const change = { ...report.change, ...none, baseline: null };
  const html = render({ history, change });
  expect(html).not.toMatch(/data-part="change"[^>]*>[^<]*<strong|unavailable/i);
  expect(html).toContain("$21,429");
});

it.each(["0", "-642.18"])("shows a total of %s as it is", (net_worth) => {
  expect(render({ net_worth })).toContain(net_worth === "0" ? "$0<" : "-$642<");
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
  expect(html).toMatch(/View data<\/summary><p[^>]*>No data for Nov 2025\./);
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

it("says nothing about a change that nobody can tell", () => {
  const change = { ...report.change, amount: null, percent: null };
  for (const net_worth of [report.net_worth, null]) {
    const html = render({ history: cut, change, net_worth });
    expect(html).toContain('role="slider"');
    expect(html).not.toMatch(/since Aug 31|Change unavailable/);
  }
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
  expect(html).toContain("No USD balance is known yet.");
});

const daily = (amounts: (string | null)[], joined = 0) => {
  const start = Date.UTC(2025, 11, 31) - (amounts.length - 1) * 86_400_000;
  return amounts.map((amount, index) => {
    const day = new Date(start + index * 86_400_000).toISOString().slice(0, 10);
    const none = { amount: null, percent: null };
    return {
      day,
      period: day,
      amount,
      partial: amount === null,
      change: index === joined ? none : same,
      change_to_end: index < joined ? none : { amount: "12", percent: "1.00" },
    };
  });
};
const young = (amounts: (string | null)[], joined = 0) => {
  const recent = {
    ...report,
    interval: "day" as const,
    change: { ...report.change, baseline: null, amount: null, percent: null },
    history: daily(amounts, joined),
  };
  return renderToStaticMarkup(
    <NetWorth
      report={{ ...report, history: report.history.slice(3), recent }}
    />,
  );
};

it("keeps a few days of balances to a line of text", () => {
  const html = young([null, "11", "12", "13"]);
  expect(html).toContain("Tracking this balance since Dec 29");
  expect(html).not.toMatch(/role="slider"|View data|High|<strong/);
  expect(young(["21429.52"])).not.toContain("Tracking");
});

it("draws two weeks by day, from where the same accounts count", () => {
  const days = Array.from({ length: 20 }, (_, day) => String(100 + day));
  const html = young(days, 3);
  expect(html).toContain('aria-label="Net worth by day"');
  expect(slider(html)).toContain('aria-valuemax="17"');
  expect(html).toContain("+$12.00 (+1.00%)</strong> since Dec 15, 2025");
  // Too few of them are left where an account came later.
  expect(young(days, 15)).not.toContain('role="slider"');
});

it("leaves the unused months before the first balance out", () => {
  const empty = { ...report.history[0], amount: null, partial: true };
  const history = [
    { ...empty, period: "2025-07", day: "2025-07-31" },
    { ...empty, period: "2025-08", day: "2025-08-31" },
    ...report.history,
  ];
  expect(slider(render({ history }))).toContain('aria-valuemax="4"');
});

type Estimate = NonNullable<Report["estimated_history"]>;
const none = { amount: null, percent: null, estimated: true };
const more = { amount: "100", percent: "2.50", estimated: true };
const guessed = [null, "4000", "4100", "21429.52"];
const estimate: Estimate = {
  covers: "net_worth",
  left_out: [],
  reported_from: "2025-12-26",
  change: {
    since: "2025-10-31",
    baseline: "4000",
    amount: "17429.52",
    percent: "435.74",
    estimated: true,
  },
  history: report.history.map((point, index) => ({
    ...point,
    amount: guessed[index],
    estimated: index === 1 || index === 2,
    change: index > 1 ? more : none,
    change_to_end: more,
  })),
};
const accounts = [{ id: "ira", name: "My IRA" }];
const guess = (
  changes: Partial<Estimate> = {},
  over: Partial<Report> = {},
  names: typeof accounts | null = accounts,
) =>
  renderToStaticMarkup(
    <Balances
      report={{
        ...report,
        ...over,
        estimated_history: { ...estimate, ...changes },
      }}
      accounts={names}
    />,
  );

it("draws estimated months lighter, without a word on the hills", () => {
  const html = guess();
  expect(html).toContain('data-part="estimate"');
  expect(html).toContain('data-part="estimate-line"');
  expect(html).not.toMatch(/>Estimated( high[^<]*)?<\/span>/);
  expect(html).toContain(">High $21,429.52<");
  // One dashed line, as the only solid stretch would be past the last month.
  expect(html).not.toContain('data-part="line"');
  expect(render()).not.toMatch(/estimate/i);
  // An older API does not send the field at all.
  expect(render({ estimated_history: undefined })).toBe(render());
});

it("tells screen readers that a change is estimated", () => {
  expect(guess()).toContain(
    '+$17,429.52 (+435.74%)</strong> since Oct 31, 2025<span class="sr-only">, estimated</span>',
  );
  expect(slider(guess())).toContain(
    "Dec 2025: $21,429.52. +$100.00 (+2.50%) from Nov 2025, estimated",
  );
  const reported = { ...estimate.change!, estimated: false };
  expect(guess({ change: reported })).toMatch(/since Oct 31, 2025<\/p>/);
  const none = { amount: null, percent: null, estimated: true };
  const history = estimate.history.map((point) => ({
    ...point,
    change_to_end: none,
  }));
  expect(guess({ change: null, history })).not.toMatch(
    /Change unavailable|<strong>[+-]/,
  );
});

it("names an estimated month to screen readers, also when it is partial", () => {
  const history = estimate.history
    .slice(0, 3)
    .map((point, index) => (index ? point : { ...point, amount: "3900" }));
  expect(slider(guess({ history }))).toContain(
    'Nov 2025: $4,100.00 (estimated). +$100.00 (+2.50%) from Oct 2025"',
  );
  const partial = history.map((point) => ({ ...point, partial: true }));
  expect(slider(guess({ history: partial }))).toContain(
    "Nov 2025: $4,100.00 (estimated, partial). ",
  );
  expect(guess({ history })).toContain(">High $4,100.00<");
});

it("names the estimated months in the table", () => {
  const html = guess();
  expect(html).toContain("Estimated figures for Oct 2025 to Nov 2025.");
  const table = /<table.*<\/table>/.exec(html)![0];
  expect(table.match(/>Estimated<\/td>/g)).toHaveLength(2);
  expect(table.match(/>Complete<\/td>/g)).toHaveLength(1);
});

it("says in a few words what the dashed line is, and the rest on request", () => {
  const html = guess({ left_out: ["ira"] });
  expect(html).toContain("The dashed line is an estimate.</p>");
  const folded = /<details.*?<\/details>/.exec(html)![0];
  expect(folded).toContain("About this total</summary>");
  for (const words of [
    "worked out from your transactions up to Dec 26, 2025. A missing one makes every earlier day wrong.",
    "Not in the hills, because past balances are not known: My IRA.",
  ]) {
    expect(html.split(words)).toHaveLength(2);
    expect(folded).toContain(words);
  }
  expect(guess()).not.toContain("Not in the hills");
});

it("leaves out warnings about the reported balances alone", () => {
  const warnings = [
    {
      code: "change_unavailable",
      message: "Other accounts.",
      account_ids: [],
      transaction_ids: [],
    },
  ] as Report["warnings"];
  expect(guess({}, { warnings })).not.toContain("Other accounts.");
  const plain = { ...report, warnings };
  expect(
    renderToStaticMarkup(<Balances report={plain} accounts={accounts} />),
  ).toContain("Other accounts.");
});

it("keeps cash minus cards off until it is asked for", () => {
  const html = guess({ covers: "cash_and_cards", left_out: ["ira"] });
  expect(slider(html)).toContain('aria-label="Net worth by month"');
  expect(html).not.toContain('data-part="estimate"');
  expect(html).not.toContain("The dashed line is an estimate.");
  expect(html).not.toContain("Not in the hills");
  expect(html).toContain('<button type="button" aria-pressed="false"');
  // The change is that of net worth, from the reported balances.
  expect(html).toContain(
    "+$3,429.52 (+19.05%)</strong> since Aug 31, 2025</p>",
  );
  expect(html).not.toContain("in cash minus cards");
  expect(guess()).not.toContain("aria-pressed");
});

it("does not draw a line where another account starts", () => {
  const history = estimate.history.map((point, index) => ({
    ...point,
    change: index === 2 ? none : more,
  }));
  const line = (html: string) =>
    /data-part="estimate-line" d="([^"]*)"/.exec(html)![1].match(/M/g);
  expect(line(guess())).toHaveLength(1);
  expect(line(guess({ history }))).toHaveLength(2);
});

it("keeps the same two birds beside the sun without a gap or a drawable history", () => {
  for (const amount of ["10", null]) {
    const html = render({
      history: report.history.map((point) => ({ ...point, amount })),
    });
    expect(html.match(/hills-sun/g)).toHaveLength(1);
    expect(html.match(/hills-birds/g)).toHaveLength(1);
    const birds = html.split("hills-birds")[1].split("</svg>")[0];
    expect(birds.match(/<path/g)).toHaveLength(2);
    // Only very large text on a phone takes their place.
    expect(birds.replace("@max-[15rem]:hidden", "")).not.toMatch(
      /hidden|invisible/,
    );
  }
});

it("dates a balance that was typed in by itself", () => {
  const typed = (oldest_balance: string) =>
    renderToStaticMarkup(
      <NetWorth
        report={{ ...report, history: [], oldest_balance, day: "2026-02-01" }}
        only={{ kind: "cash", source: "manual" }}
      />,
    );
  expect(typed("2026-02-01")).toContain("Updated by hand · Today");
  // The report can move on without it, such as when another account is put away.
  const older = typed("2025-12-03");
  expect(older).toContain("Cash balance");
  expect(older).toMatch(/Updated by hand · As of <time[^>]*>Dec 3, 2025/);
  expect(older).not.toMatch(/Today|Oldest/);
});
