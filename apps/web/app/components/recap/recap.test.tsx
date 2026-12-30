import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { recaps } from "../../preview/pace/recaps";
import type { Recaps } from "../cash-flow-view/model";
import { MonthRecap } from "./recap";

const none = () => {};
const show = (name: string, list: Recaps = recaps(name)!, at = 0) =>
  render(
    <MonthRecap
      recap={list.months[at]}
      before={list.months[at + 1]}
      show={none}
      remember={none}
    />,
  );
const text = (html: string) =>
  html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("the recap of a finished month", () => {
  it("says what changed, with exact amounts", () => {
    const found = text(show("normal"));
    expect(found).toContain(
      "What changed since October You kept $468 more Income +$300.00, spending -$168.00.",
    );
    expect(found).toContain(
      "Income rose by $300 Synthetic Employer accounted for all of it. Synthetic Employer October $4,500.00 · November $4,800.00",
    );
    expect(found).toContain(
      "Groceries fell by $98 Maple Market accounted for $72.00. The other $26.00 came from others. See both months",
    );
  });

  it("does not repeat what was kept", () => {
    const found = text(show("normal"));
    expect(found).not.toMatch(/2,488|52%/);
  });

  it("keeps net worth and rewards on their own", () => {
    const found = text(show("normal"));
    expect(found).toContain(
      "Balances &amp; rewards Net worth change Oct 31 – Nov 30 +$1,960.00",
    );
    expect(found).toContain("Card rewards Estimated About $25.60");
    expect(show("normal")).toContain('href="/overview"');
  });

  it("names a shortfall without saying that anything was kept", () => {
    const found = text(show("overspent"));
    expect(found).toContain("Income fell by $2,700");
    expect(found).toContain("Cash flow fell by $2,532");
    expect(found).not.toContain("You kept");
  });

  it("keeps the cents that there are, and mixed parts apart", () => {
    const list = structuredClone(recaps("normal")!);
    const { headlines } = list.months[0].change!.parts!;
    headlines[0].change = "468.05";
    headlines[2].party = {
      ...headlines[2].party!,
      change: "-110.00",
      rest: "12.00",
    };
    const found = text(show("normal", list));
    expect(found).toContain("You kept $468.05 more");
    expect(found).toContain("Maple Market -$110.00, others +$12.00.");
  });

  it("does not judge a month that is not all known", () => {
    const found = text(show("missing"));
    expect(found).toContain("November recap");
    expect(found).toContain("We can’t compare full months");
    expect(found).toContain(
      "Net worth change unavailable Balances for the same accounts are needed on Oct 31 and Nov 30.",
    );
    expect(found).not.toMatch(/You kept|What changed|Card rewards/);
  });

  it.each([
    ["unsaved", "could not be saved, so these amounts can be wrong"],
    [
      "undecided",
      "Some transactions of November are pending or need an answer",
    ],
    [
      "currencies",
      "Transactions of November in other currencies are not counted",
    ],
    ["quiet", "No single change of $50.00 or more"],
    ["left_out", "An account is left out, because its balance"],
    ["left_out", "Oct 31 – Nov 30 (partial)"],
    ["stale", "The oldest balance in it is from Sep 3, 2026."],
  ])("explains a month that is %s", (name, sentence) => {
    expect(text(show(name))).toContain(sentence);
    expect(text(show("normal"))).not.toContain(sentence);
  });

  it("says when the month before can still change", () => {
    const list = recaps("normal")!;
    list.months[1].undecided = true;
    expect(text(show("normal", list))).toContain(
      "Some transactions of October are pending or need an answer from you, so the comparison can still change.",
    );
  });

  it("claims no change without a comparison", () => {
    for (const name of ["missing", "unsaved", "currencies", "old-parts"])
      expect(text(show(name))).not.toContain("What changed");
    expect(text(show("normal", undefined, 1))).toContain(
      "This is the earliest month here, so it is not compared.",
    );
  });

  it("leads to the transactions of the month", () => {
    expect(show("normal")).toContain(
      'href="/transactions?start=2026-11-01&amp;end=2026-12-01"',
    );
  });
});
