import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AS_OF, breakdown } from "../../preview/pace/cash";
import { accounts } from "../../preview/pace/fixtures";
import { recaps } from "../../preview/pace/recaps";
import { dates, incomeBefore, standing, totals, type Period } from "./model";
import { Headline, Lists } from "./statement";

const month = (name: string, label: string): Period =>
  breakdown(name, "month").periods.find(({ period }) => period === label)!;
const text = (html: string) =>
  html
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ")
    .replace(/ (\.\d\d)/g, "$1");

function headline(p: Period, name: string, change = {}) {
  const found = standing(p, recaps(name));
  return text(
    render(
      <Headline
        period={p}
        asOf={AS_OF}
        recap={found.recap && { ...found.recap, ...change }}
        missing={found.missing}
        known={found.known}
        accounts={accounts}
        numbers="always"
      />,
    ),
  );
}

describe("what can be said about a period", () => {
  it("follows the recap of a finished month", () => {
    const p = month("normal", "2026-11");
    expect(standing(p, recaps("normal"))).toMatchObject({
      known: true,
      comparable: true,
    });
    // Nobody can see in the breakdown that a bank stopped answering.
    expect(standing(p, recaps("missing"))).toMatchObject({
      known: false,
      comparable: false,
    });
    expect(standing(p, recaps("unsaved")).comparable).toBe(false);
  });

  it("compares nothing with a month that has a gap", () => {
    const p = month("normal", "2026-12");
    expect(standing(p, recaps("normal")).comparable).toBe(true);
    for (const name of ["missing", "unsaved", "currencies"])
      expect(standing(p, recaps(name))).toMatchObject({
        known: true,
        comparable: false,
      });
  });

  it("follows the finished months of a quarter and a year", () => {
    for (const interval of ["quarter", "year"] as const) {
      const [p] = breakdown("normal", interval).periods.slice(-1);
      expect(standing(p, recaps("normal")).known).toBe(true);
      expect(standing(p, recaps("missing"))).toMatchObject({
        known: false,
        comparable: false,
        missing: [accounts[0].id],
      });
    }
  });

  it("says nothing about a quarter with a month that nobody has", () => {
    const [p] = breakdown("normal", "quarter").periods.slice(-1);
    const all = recaps("normal")!;
    // Also when it is the newest one.
    const known = { ...all, months: all.months.slice(1) };
    expect(standing(p, known)).toMatchObject({
      known: false,
      comparable: false,
      empty: ["2026-11"],
    });
    const html = text(
      render(
        <Headline
          period={p}
          asOf={AS_OF}
          {...standing(p, known)}
          accounts={accounts}
          numbers="always"
        />,
      ),
    );
    expect(html).toContain("No transactions in November.");
    // December goes on.
    expect(standing(p, all).empty).toEqual([]);
  });

  it("has the dates so far, also on the first day", () => {
    const p = month("normal", "2026-12");
    expect(dates(p, "2026-12-01T09:00:00Z")).toBe("Dec 1, 2026");
    expect(dates(p, "2026-12-30T09:00:00Z")).toBe("Dec 1–30, 2026");
    expect(dates(p, "2027-01-05T09:00:00Z")).toBe("Dec 1–31, 2026");
  });

  it("follows the first day of each account without one", () => {
    expect(standing(month("missing", "2026-11")).known).toBe(false);
    expect(
      standing(month("normal", "2026-12"), recaps("normal")),
    ).toMatchObject({ recap: undefined, known: true, comparable: true });
    // An older API names no accounts.
    expect(standing(month("older-api", "2026-12")).known).toBe(true);
  });

  it("has the income of before, also from an older API", () => {
    const expected = { income: "4500.00", change: "300.00", net: "468.00" };
    for (const name of ["normal", "older-api"]) {
      const { recap } = standing(month(name, "2026-11"), recaps("normal"));
      expect(
        incomeBefore(month(name, "2026-11"), month(name, "2026-10"), recap),
      ).toEqual(expected);
    }
    expect(
      incomeBefore(month("older-api", "2026-12"), month("normal", "2026-11")),
    ).toBeNull();
  });
});

describe("the ribbons", () => {
  const sum = (lines: { amount: string }[]) =>
    lines.reduce(
      (all, { amount }) => all + Math.round(Number(amount) * 100),
      0,
    );

  it.each(["normal", "overspent", "refunds", "even"])(
    "have the same on both sides of %s",
    (name) => {
      const { left, right } = totals(month(name, "2026-12"))!;
      expect(sum(left)).toBe(sum(right));
    },
  );

  it("name a shortfall on the left", () => {
    const { left, right } = totals(month("overspent", "2026-12"))!;
    expect(left.map(({ key, amount }) => [key, amount])).toEqual([
      ["income", "1800.00"],
      ["shortfall", "340.80"],
    ]);
    expect(right.map(({ key }) => key)).toEqual(["spending"]);
  });

  it("are left out where no income is known", () => {
    expect(totals(month("no-income", "2026-12"))).toBeNull();
    expect(totals(month("empty", "2026-12"))).toBeNull();
  });
});

describe("the headline", () => {
  it("says what was kept", () => {
    expect(headline(month("normal", "2026-11"), "normal")).toContain(
      "You kept $2,488.00 52% of income Nov 1–30, 2026",
    );
    expect(
      headline(month("normal", "2026-11"), "normal", { percent: "0.31" }),
    ).toContain("under 1% of income");
    // The month still goes on.
    const now = headline(month("normal", "2026-12"), "normal");
    expect(now).toContain("You kept $2,659.20 Dec 1–30, 2026");
    expect(now).not.toContain("%");
  });

  it("names a shortfall without a percentage", () => {
    const found = headline(month("overspent", "2026-11"), "overspent");
    expect(found).toContain("Spent above income $512.00");
    expect(found).not.toContain("%");
  });

  it("names the accounts that are not known, and no net", () => {
    const found = headline(month("missing", "2026-11"), "missing");
    expect(found).toContain(
      "Recorded spending $892.40 Partial coverage · Nov 1–30, 2026 Recorded income $2,400.00. Activity from Synthetic travel card starts Nov 18.",
    );
    expect(found).not.toMatch(/kept|1,507/);
    expect(headline(month("normal", "2026-11"), "missing")).toContain(
      "Part of November is missing from Synthetic travel card. That may need a new sign-in or a newer file.",
    );
  });

  it("makes up no zero for income", () => {
    const found = headline(month("empty", "2026-12"), "empty");
    expect(found).toContain("Recorded spending $53.60");
    expect(found).toContain("No income is known for these dates");
    expect(found).not.toContain("$0");
  });
});

it("replaces income with spending detail in the paged view", () => {
  const line = {
    key: "housing",
    name: "Housing",
    amount: "12.34",
    fill: "blue",
    category: "housing",
  };
  const html = render(
    <Lists
      left={[{ ...line, key: "pay", name: "Salary" }]}
      right={[line]}
      selected="housing"
      pick={() => {}}
      detail={<p>Selected purchases</p>}
    />,
  );
  expect(html).toContain("Housing");
  expect(html).toContain("Selected purchases");
  expect(html).not.toContain("Where it came from");
});
