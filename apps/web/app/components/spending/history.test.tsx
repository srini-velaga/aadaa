import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AS_OF, breakdown } from "../../preview/pace/cash";
import { accounts, CARD } from "../../preview/pace/fixtures";
import { PeriodSummary, SpendingByPeriod } from "./history";

const text = (html: string) => html.replace(/<[^>]+>/g, "");
const year = breakdown("established", "month").periods;
const list = (at: number) =>
  render(
    <SpendingByPeriod
      periods={year}
      at={at}
      asOf={AS_OF}
      interval="month"
      onPick={() => {}}
    />,
  );
const summary = (period: (typeof year)[number], missing: string[] = []) =>
  text(
    render(
      <PeriodSummary
        period={period}
        asOf={AS_OF}
        missing={missing}
        accounts={[
          ...accounts,
          { id: "savings", name: "Savings", kind: "savings" },
        ]}
      />,
    ),
  );

describe("spending by period", () => {
  it("starts with the newest months and marks the chosen one", () => {
    const html = list(11);
    expect(html.match(/<li/g)).toHaveLength(6);
    expect(text(html)).toMatch(
      /^Monthly spendingDecember 2026 · so far\$2,140.80November 2026\$2,312.00/,
    );
    expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
    expect(text(html)).toContain("Show 6 earlier");
  });

  it("reaches a chosen month further back, with gaps and refunds as they are", () => {
    const html = list(0);
    expect(html.match(/<li/g)).toHaveLength(12);
    expect(text(html)).toContain("May 2026-$40.00");
    expect(text(html)).toContain("April 2026$0.00March 2026No transactions");
    expect(text(html)).not.toContain("earlier");
    // Neither a gap, nothing spent nor a refund has a bar.
    expect(html.match(/style="width/g)).toHaveLength(9);
  });
});

describe("the amount of a period", () => {
  it("names the period and its dates", () => {
    expect(summary(year[11])).toBe(
      "December 2026 so far$2,140.80Dec 1–30, 2026",
    );
    expect(summary(year[10])).toBe("November 2026$2,312.00Nov 1–30, 2026");
  });

  it("never calls a gap zero", () => {
    expect(summary(year[2])).toBe("March 2026No transactionsMar 1–31, 2026");
  });

  it("says what is missing from it", () => {
    const [period] = breakdown("two-days", "month").periods;
    expect(summary(period)).toBe(
      "December 2026 so far$53.60Dec 1–30, 2026 · PartialActivity from Synthetic checking starts Dec 29.",
    );
    // Only the recap of a finished month knows of a gap at its end.
    expect(summary(year[10], [CARD])).toMatch(
      /Nov 1–30, 2026 · PartialPart of November is missing from /,
    );
    // Nothing is spent from this one.
    expect(summary(year[10], ["savings"])).toBe(summary(year[10]));
  });
});
