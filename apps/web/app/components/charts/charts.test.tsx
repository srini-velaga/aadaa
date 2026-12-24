import { palette } from "../../palette";
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import ChartsPreviewPage from "../../preview/charts/page";
import {
  formatBarAmount,
  formatExactAmount,
  resolveLocale,
  coverageOfAccount,
  sharesOfTotal,
} from "./charts-format";
import { fillPeriods } from "./charts-periods";
import {
  buildCashFlowView,
  buildNetWorthView,
  buildRankedView,
  type ChartView,
} from "./charts-views";
import {
  syntheticAllocation,
  syntheticCashFlow,
  syntheticNetWorth,
  syntheticSpending,
} from "./charts.fixtures";
import type { NetWorthData } from "./charts.types";
import { echarts } from "./echarts-runtime";
import {
  AllocationChart,
  CashFlowChart,
  NetWorthChart,
  SpendingChart,
} from "./index";

function draw(view: ChartView | null): string {
  if (!view) throw new Error("expected a drawable view");
  const chart = echarts.init(null, null, {
    renderer: "svg",
    ssr: true,
    width: 640,
    height: 320,
  });
  chart.setOption(view.option);
  const svg = chart.renderToSVGString();
  chart.dispose();
  return svg;
}

/** Joined stretches of one line series, as lists of x and y positions. */
function joinedRuns(svg: string, color: string): string[] {
  const path = [...svg.matchAll(/<path [^>]*>/g)]
    .map(([tag]) => tag)
    .find((tag) => tag.includes('fill="none"') && tag.includes(color));
  return (path?.match(/ d="([^"]+)"/)?.[1] ?? "")
    .split("M")
    .filter((part) => part.includes("L"));
}

const cells = (html: string) =>
  [...html.matchAll(/<t[dh][^>]*>(.*?)<\/t[dh]>/g)].map((match) => match[1]);

describe("missing periods", () => {
  it("breaks the net worth line at every gap instead of joining it", () => {
    const view = buildNetWorthView(syntheticNetWorth, "en-US");
    const svg = draw(view);
    const runs = joinedRuns(svg, palette["series-primary"]);
    // January to March, then October to December. Nothing joins across.
    expect(runs.map((run) => run.split("L").length)).toEqual([3, 3]);
    // June and August stand alone, so they need a visible marker. November
    // is partial and December is the latest point.
    const markers = [...svg.matchAll(/matrix[^>]* ecmeta_data_index="(\d+)"/g)];
    expect(markers.map((match) => match[1])).toEqual(["5", "7", "10", "11"]);
  });

  it.each([
    ["a year of days", 365, [40, 41, 42, 200]],
    ["a few days", 7, [3]],
  ])("shades exactly the missing periods across %s", (_, count, missing) => {
    const start = Date.UTC(2026, 0, 1);
    const view = buildNetWorthView(
      {
        currency: "USD",
        interval: "day",
        points: Array.from({ length: count }, (_value, index) => ({
          period: new Date(start + index * 86_400_000)
            .toISOString()
            .slice(0, 10),
          amount: missing.includes(index) ? null : "100.00",
        })),
      },
      "en-US",
    );
    const svg = draw(view);
    const areas = [...svg.matchAll(/<polygon points="([^"]+)"/g)].map(
      ([, points]) => {
        const xs = points.split(" ").filter((_value, index) => index % 2 === 0);
        return [Math.min(...xs.map(Number)), Math.max(...xs.map(Number))];
      },
    );
    const [left, right] = (() => {
      const axis = svg.match(/<path d="M([\d.]+) [\d.]+L([\d.]+) /);
      return [Number(axis?.[1]), Number(axis?.[2])];
    })();
    const shaded = Array.from(
      { length: count },
      (_value, index) => index,
    ).filter((index) => {
      const x = left + ((index + 0.5) * (right - left)) / count;
      return areas.some(([from, to]) => x > from && x < to);
    });
    expect(shaded).toEqual(missing);
  });

  it("keeps null, absent and unreadable values as gaps and zero as zero", () => {
    const view = buildNetWorthView(
      {
        currency: "USD",
        interval: "month",
        points: [
          { period: "2026-01", amount: "0.00" },
          { period: "2026-02", amount: null },
          { period: "2026-04", amount: "oops" },
          { period: "2026-05", amount: "5" },
        ],
      },
      "en-US",
    );
    expect(view?.rows.map((row) => row.cells[0])).toEqual([
      "$0.00",
      "Unavailable",
      "Unavailable",
      "Unavailable",
      "$5.00",
    ]);
    expect(view?.plotted[0]).toEqual([0, null, null, null, 5]);
  });

  it("shades a missing cash flow month but not a measured zero", () => {
    const view = buildCashFlowView(syntheticCashFlow, "en-US");
    expect(view?.gaps).toEqual([[2, 2]]);
    expect(view?.plotted[0]).toEqual([5200, 5200, null, 5450, 5450, 0]);
    const html = renderToStaticMarkup(
      <CashFlowChart state="ready" data={syntheticCashFlow} />,
    );
    expect(html).toContain("No data for Mar 2026.");
  });

  it("fills absent days across month and leap year ends", () => {
    expect(fillPeriods(["2028-02-28", "2028-03-01"], "day")).toEqual([
      "2028-02-28",
      "2028-02-29",
      "2028-03-01",
    ]);
    expect(fillPeriods(["2026-11", "2027-01"], "month")).toEqual([
      "2026-11",
      "2026-12",
      "2027-01",
    ]);
  });

  it("rejects duplicate, impossible and unbounded periods", () => {
    expect(fillPeriods(["2026-01", "2026-01"], "month")).toBeNull();
    expect(fillPeriods(["2026-13"], "month")).toBeNull();
    expect(fillPeriods(["2026-02-30"], "day")).toBeNull();
    expect(fillPeriods(["0001-01-01", "2026-01-01"], "day")).toBeNull();
  });

  it("orders periods that arrive out of order", () => {
    const view = buildNetWorthView(
      {
        currency: "USD",
        interval: "day",
        points: [
          { period: "2026-01-02", amount: "2" },
          { period: "2026-01-01", amount: "1" },
        ],
      },
      "en-US",
    );
    expect(view?.plotted[0]).toEqual([1, 2]);
  });
});

describe("exact amounts", () => {
  it("prints every digit it was given", () => {
    const format = (value: string, currency = "USD") =>
      formatExactAmount(value, currency, "en-US");
    expect(format("9007199254740993.25")).toBe("$9,007,199,254,740,993.25");
    expect(format("38110.905")).toBe("$38,110.905");
    expect(format("0.123456789012345678")).toBe("$0.123456789012345678");
    expect(format("-0.00")).toBe("$0.00");
    expect(format("1.2345", "JPY")).toBe("¥1.2345");
    expect(format("NaN")).toBeNull();
    expect(format("1", "ZZZ")).toBeNull();
  });

  it("puts exact values in the table even where drawing loses digits", () => {
    const html = renderToStaticMarkup(
      <NetWorthChart
        state="ready"
        data={{
          currency: "USD",
          interval: "month",
          points: [{ period: "2026-01", amount: "9007199254740993.25" }],
        }}
      />,
    );
    expect(cells(html)).toContain("$9,007,199,254,740,993.25");
  });

  it("shortens bar labels without turning an amount into zero", () => {
    const label = (amount: string | null, currency = "USD") =>
      formatBarAmount(amount, currency, "en-US", 12);
    expect(label("1850.00")).toBe("$1,850.00");
    expect(label("12.3456789012")).toBe("$12.35");
    expect(label("0.9612345678901")).toBe("$0.96");
    expect(label("12345678.90", "MXN")).toBe("MX$12.3M");
    expect(label("0.0012345678901")).toBe("");
    expect(label("-0.0012345678901")).toBe("");
    expect(label("0.000000000000000")).toBe("$0.00");
    expect(label(null)).toBe("");
    // Long currency text must not fall through to a compact zero either.
    for (const locale of ["ar-KW", "ar", "he-IL"]) {
      expect(formatBarAmount("-0.041", "KWD", locale, 12)).toBe("");
    }
  });

  it("computes shares from decimals and drops them when they mislead", () => {
    expect(sharesOfTotal(["0.1", "0.2", null], "en-US")).toEqual([
      "33.3%",
      "66.7%",
      null,
    ]);
    expect(sharesOfTotal(["99999.99", "0.01"], "en-US")).toEqual([
      "100.0%",
      "<0.1%",
    ]);
    expect(sharesOfTotal(["110", "-10", "0.01"], "en-US")).toEqual([
      "110.0%",
      "-10.0%",
      "<0.1%",
    ]);
    expect(sharesOfTotal(["5", "-10"], "en-US")).toBeNull();
    expect(sharesOfTotal(["5", "-5"], "en-US")).toBeNull();
    expect(sharesOfTotal(["0", "0.00"], "en-US")).toBeNull();
    expect(sharesOfTotal([null], "en-US")).toBeNull();
  });
});

describe("tables", () => {
  it("lists the same rows the chart draws", () => {
    const flow = renderToStaticMarkup(
      <CashFlowChart state="ready" data={syntheticCashFlow} />,
    );
    // The spending series needs the white panel to reach 3:1.
    expect(flow).toMatch(/<article\b[^>]*class="[^"]*\bbg-white\b/);
    expect(cells(flow)).toEqual(
      expect.arrayContaining(["May 2026", "$6,120.75", "-$670.75"]),
    );
    expect(flow).toContain("<caption");
    expect(flow).toContain('scope="row"');
    expect(flow).toContain('scope="col"');

    const view = buildRankedView(
      { currency: "USD", items: syntheticSpending.categories },
      "spending",
      "en-US",
    );
    expect(view?.rows.map((row) => row.label)).toEqual([
      "Housing",
      "Groceries",
      "Dining and takeaway",
      "Transport",
      "Gifts",
      "Travel",
    ]);
    expect(view?.plotted[0]).toEqual([1850, 642.18, 318.64, 204.07, 0, -45]);
  });

  it("states allocation coverage and never gives an unpriced holding a share", () => {
    const html = renderToStaticMarkup(
      <AllocationChart state="ready" data={syntheticAllocation} />,
    );
    expect(html).toContain(
      "Valued holdings cover 89.1% of the reported account value.",
    );
    expect(html).toContain(
      "No value for Synthetic Private Note (quantity 25).",
    );
    expect(cells(html)).toEqual(
      expect.arrayContaining(["Quantity", "82.125", "51.8008", "–"]),
    );
    expect(html).toContain("Shares are of the known values only.");
    const row = html.slice(html.lastIndexOf("Synthetic Private Note"));
    expect(row).toContain("Unavailable");
    expect(row).not.toMatch(/\d%|\$\d/);
  });

  it("measures allocation coverage by value, as ADR 0008 does", () => {
    const covers = (holdings: (string | null)[], account: string | null) =>
      coverageOfAccount(holdings, account, "en-US");
    expect(covers(["300", "50", "50", null], "500")).toBe("80.0%");
    expect(covers([null], "500")).toBe("0.0%");
    expect(covers(["0.10"], "500")).toBe("<0.1%");
    expect(covers(["499.99"], "500")).toBe("99.9%");
    expect(covers(["500"], "500")).toBe("100.0%");
    expect(covers(["500.01"], "500")).toBe("100.1%");
    expect(covers(["1"], null)).toBeNull();
    expect(covers(["1"], "0")).toBeNull();
    expect(covers(["1"], "-5")).toBeNull();
    expect(covers(["-1"], "500")).toBeNull();
  });

  it("marks a partial subtotal in the coverage statement and the table", () => {
    const html = renderToStaticMarkup(
      <NetWorthChart state="ready" data={syntheticNetWorth} />,
    );
    expect(html).toContain("Covers all 4 accounts.");
    expect(html).toContain("Partial figures for Nov 2026.");
    expect(html).toContain(
      "No data for Apr 2026 to May 2026, Jul 2026, and Sep 2026.",
    );
    expect(cells(html)).toContain("Partial");
  });
});

describe("coverage claims", () => {
  const points = [
    { period: "2026-01", amount: "1" },
    { period: "2026-02", amount: "2" },
  ];
  const statuses = (data: Partial<NetWorthData>) =>
    buildNetWorthView(
      { currency: "USD", interval: "month", points, ...data },
      "en-US",
    )?.rows.map((row) => row.cells[1]);

  it("never calls a figure complete when the chart leaves out accounts", () => {
    const coverage = { included: 3, total: 4, unit: "accounts" };
    expect(statuses({ coverage })).toEqual(["Partial", "Partial"]);
    const html = renderToStaticMarkup(
      <NetWorthChart
        state="ready"
        data={{ currency: "USD", interval: "month", points, coverage }}
      />,
    );
    expect(html).toContain("Covers 3 of 4 accounts.");
    expect(html).toContain("Every figure shown is partial.");
    expect(html).not.toContain("Complete");
  });

  it("does not call partial periods gaps when it shortens the list", () => {
    const view = buildNetWorthView(
      {
        currency: "USD",
        interval: "month",
        points: Array.from({ length: 12 }, (_, index) => ({
          period: `2026-${String(index + 1).padStart(2, "0")}`,
          amount: "1",
          partial: index % 2 === 0,
        })),
      },
      "en-US",
    );
    expect(view?.statements).toEqual([
      "Partial figures for Jan 2026, Mar 2026, May 2026, Jul 2026, and 2 more.",
    ]);
  });

  it("does not claim completeness that nobody stated", () => {
    expect(statuses({})).toEqual(["Not stated", "Not stated"]);
    expect(
      statuses({ coverage: { included: 4, total: 4, unit: "accounts" } }),
    ).toEqual(["Complete", "Complete"]);
  });
});

describe("locales and axis labels", () => {
  it.each([
    [["5000.00", "5000.01", "5000.02"]],
    [["0.001", "0.002", "0.0015"]],
    [["1000000", "1000200", "1000100"]],
    [["1000000", "1100000"]],
    [["-3", "4"]],
    [["0", "0"]],
    [["12345678.90"]],
  ])("gives every net worth tick its own label for %j", (amounts) => {
    const svg = draw(
      buildNetWorthView(
        {
          currency: "USD",
          interval: "month",
          points: amounts.map((amount, index) => ({
            period: `2026-0${index + 1}`,
            amount,
          })),
        },
        "en-US",
      ),
    );
    const ticks = [...svg.matchAll(/>(-?\$[^<]+)</g)].map((match) => match[1]);
    expect(ticks.length).toBeGreaterThan(1);
    expect(new Set(ticks).size).toBe(ticks.length);
  });

  it("keeps whole dollar ticks on bars that differ by cents", () => {
    const svg = draw(
      buildCashFlowView(
        {
          currency: "USD",
          months: [
            {
              period: "2026-01",
              income: "5000.00",
              spending: "5000.01",
              net: "4999.99",
            },
          ],
        },
        "en-US",
      ),
    );
    expect(svg).toContain(">$2,000<");
  });

  it("falls back instead of throwing on a malformed locale", () => {
    expect(resolveLocale("en_US")).toBe("en-US");
    expect(resolveLocale("")).toBe("en-US");
    expect(resolveLocale("de-de")).toBe("de-DE");
    for (const locale of ["en_US", ""]) {
      const html = renderToStaticMarkup(
        <NetWorthChart
          state="ready"
          data={syntheticNetWorth}
          locale={locale}
        />,
      );
      expect(cells(html)).toContain("$41,250.10");
    }
  });

  it("writes shares in the same number style as amounts", () => {
    const shares = sharesOfTotal(["4", "3"], "de-DE");
    expect(shares?.map((share) => share?.replace(/\s/g, " "))).toEqual([
      "57,1 %",
      "42,9 %",
    ]);
  });
});

describe("states", () => {
  const charts = [
    NetWorthChart,
    CashFlowChart,
    SpendingChart,
    AllocationChart,
  ] as const;

  it.each(charts)(
    "covers loading, empty and failed without amounts",
    (Chart) => {
      const loading = renderToStaticMarkup(<Chart state="loading" />);
      expect(loading).toContain('aria-busy="true"');
      const empty = renderToStaticMarkup(<Chart state="empty" />);
      expect(empty).toContain("No data yet");
      const failed = renderToStaticMarkup(
        <Chart state="failed" onRetry={() => {}} />,
      );
      expect(failed).toContain('role="status"');
      expect(failed).toContain("Try again");
      for (const html of [loading, empty, failed]) {
        expect(html).not.toMatch(/\$\d/);
        expect(html).not.toContain("<table");
      }
    },
  );

  it("treats an empty list as empty, not as a zero chart", () => {
    const html = renderToStaticMarkup(
      <SpendingChart
        state="ready"
        data={{ currency: "USD", categories: [] }}
      />,
    );
    expect(html).toContain("No data yet");
  });

  it("keeps the table when every value is missing", () => {
    const html = renderToStaticMarkup(
      <NetWorthChart
        state="ready"
        data={{
          currency: "USD",
          interval: "month",
          points: [{ period: "2026-01", amount: null }],
        }}
      />,
    );
    expect(html).toContain("No values are available to draw.");
    expect(cells(html)).toContain("Unavailable");
    expect(html).not.toContain('role="slider"');
  });

  it("fails visibly on data it cannot trust", () => {
    for (const data of [
      { ...syntheticNetWorth, currency: "ZZZ" },
      {
        ...syntheticNetWorth,
        points: [
          { period: "2026-01", amount: "1" },
          { period: "2026-01", amount: "2" },
        ],
      },
    ]) {
      const html = renderToStaticMarkup(
        <NetWorthChart state="ready" data={data} />,
      );
      expect(html).toContain("could not be read");
      expect(html).not.toContain("<table");
    }
  });
});

describe("boundaries", () => {
  it("renders the preview page with every chart", () => {
    const html = renderToStaticMarkup(<ChartsPreviewPage />);
    for (const title of [
      "Net worth",
      "Monthly cash flow",
      "Spending by category",
      "Allocation",
    ]) {
      expect(html).toContain(title);
    }
  });

  it("stays independent of data fetching and API clients", () => {
    for (const file of readdirSync(__dirname)) {
      if (file.includes(".test.")) continue;
      const source = readFileSync(resolve(__dirname, file), "utf8");
      expect(source).not.toContain("@finance/api-client");
      expect(source).not.toMatch(/\bfetch\s*\(/);
    }
  });
});
