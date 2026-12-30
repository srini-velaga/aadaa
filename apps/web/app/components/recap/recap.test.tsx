import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { accounts } from "../../preview/pace/fixtures";
import { recaps } from "../../preview/pace/recaps";
import { Review } from "./recap";

const none = () => {};
const show = (name: string, props = {}) =>
  render(
    <Review
      recaps={recaps(name)!}
      accounts={accounts}
      choose={none}
      show={none}
      remember={none}
      {...props}
    />,
  );
const text = (html: string) =>
  html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("the review of a month", () => {
  it("shows what was kept, and net worth on its own", () => {
    const found = text(show("normal")).replace("$1,840 .00", "$1,840.00");
    expect(found).toContain(
      "December 2025 in review You kept $1,840.00 23% of income",
    );
    expect(found).toContain("Income $8,000.00 +$300.00 vs November");
    expect(found).toContain("Spending $6,160.00 -$120.00 vs November");
    expect(found).toContain(
      "Net worth change +$1,920.00 Nov 30 to Dec 31, 2025",
    );
    expect(found).toContain("Card rewards About $23.10 Estimate");
    expect(found).toContain("Kept $1,840.00 $1,420.00 +$420.00");
  });

  it("names a shortfall and gives it no percentage", () => {
    const found = text(show("overspent"));
    expect(found).toContain("You overspent $512 .34");
    expect(found).toContain("Income $0.00 -$7,700.00 vs November");
    expect(found).not.toContain("of income 0%");
    expect(found).not.toMatch(/\d% of income/);
  });

  it("does not judge a month that is not all known", () => {
    const found = text(show("missing"));
    expect(found).toContain("Not all of December is known");
    expect(found).toContain(
      "Part of December is missing from Synthetic travel card. That may need a new sign-in",
    );
    expect(found).not.toMatch(/You kept|vs November|Card rewards|% of income/);
    expect(found).toContain("Income $8,000.00");
    expect(found).toContain("Net worth change –");
  });

  it("says when transactions may be missing", () => {
    const found = text(show("unsaved"));
    expect(found).toContain(
      "could not be saved, so these amounts can be wrong",
    );
    expect(found).not.toMatch(/% of income|vs November/);
  });

  it("says when amounts can still change", () => {
    const found = text(show("undecided"));
    expect(found).toContain(
      "Some transactions of December are pending or need an answer from you",
    );
    expect(found).toContain("You kept");
    expect(found).not.toMatch(/% of income/);
  });

  it("says when another currency is not counted", () => {
    const found = text(show("currencies"));
    expect(found).toContain(
      "Transactions of December in other currencies are not counted.",
    );
    expect(found).not.toMatch(/% of income|vs November/);
  });

  it("asks about an account that may be a copy", () => {
    const html = show("copies");
    expect(text(html)).toContain("may be a copy of one you already have");
    expect(html).toContain('href="/overview#accounts"');
    expect(text(show("normal"))).not.toContain("may be a copy");
  });

  it("says what is left out of the totals and of net worth", () => {
    const found = text(show("left_out"));
    expect(found).toContain("1 one-sided transfer left out");
    expect(found).toContain("Dec 20, 2025 · Synthetic travel card");
    expect(found).toContain("Nov 30 to Dec 31, 2025 (partial)");
    expect(found).toContain("An account is left out, because its balance");
    expect(text(show("normal"))).not.toMatch(/one-sided|partial|left out/);
  });

  it("says when the month before can still change", () => {
    const open = recaps("normal")!;
    open.months[1].undecided = true;
    const found = text(show("normal", { recaps: open }));
    expect(found).toContain(
      "Some transactions of November are pending or need an answer from you, so the comparison can still change.",
    );
    expect(found).toContain("vs November");
  });

  it("says what changed, with exact amounts", () => {
    const found = text(show("normal"));
    expect(found).toContain(
      "What changed You kept $420.00 more See breakdown Income +$300.00, spending -$120.00",
    );
    expect(found).toContain(
      "Income rose $300.00 See breakdown Synthetic Employer accounted for all of it",
    );
    expect(found).toContain(
      "Dining rose $145.00 See both months Corner Café accounted for $112.00",
    );
    // The details have the rest of it, and what is too small or too many to say.
    expect(found).toContain(
      "Dining Corner Café +$112.00, others +$33.00 $305.00 $160.00 +$145.00",
    );
    expect(found).toContain("Groceries $2,655.00 $2,780.00 -$125.00");
  });

  it("says that nothing was kept in a month that cost more", () => {
    const found = text(show("overspent"));
    expect(found).toContain("Income fell $7,700.00");
    expect(found).toContain("Dining fell $5,767.66");
    expect(found).toContain("$1,932.34 less was left over");
    expect(found).not.toContain("You kept");

    const mixed = structuredClone(recaps("normal")!);
    mixed.months[0].change!.parts!.headlines[1].party!.alone = false;
    expect(text(show("normal", { recaps: mixed }))).toContain(
      "Synthetic Employer accounted for $300.00",
    );

    const better = structuredClone(recaps("overspent")!);
    better.months[1].kept = "-812.34";
    const { change } = better.months[0];
    change!.income = "0.00";
    change!.parts!.headlines[2].change = "300.00";
    const shown = text(show("overspent", { recaps: better }));
    expect(shown).toContain(
      "You overspent $300.00 less See breakdown Income unchanged, spending -$5,767.66",
    );

    const kept = structuredClone(recaps("normal")!);
    kept.months[1].kept = "-420.00";
    expect(text(show("normal", { recaps: kept }))).toContain(
      "$420.00 more was left over",
    );
  });

  it("says when nothing changed much, and nothing without a comparison", () => {
    expect(text(show("quiet"))).toContain(
      "No single change of $50.00 or more from November.",
    );
    for (const name of ["missing", "unsaved", "old-parts"])
      expect(text(show(name))).not.toContain("What changed");
    expect(text(show("normal", { month: "2025-11" }))).not.toContain(
      "What changed",
    );
    expect(text(show("old-parts"))).toContain("Kept $1,840.00 $1,420.00");
  });

  it("dates an older balance", () => {
    const sentence = "The oldest balance in it is from Oct 3, 2025.";
    expect(text(show("stale"))).toContain(sentence);
    expect(text(show("normal"))).not.toContain("The oldest balance");
  });

  it("opens the month that was chosen, or the newest", () => {
    const november = text(show("normal", { month: "2025-11" }));
    expect(november).toContain("November 2025 in review");
    expect(november).toContain("This is the earliest month here");
    expect(november).toContain("View November transactions");
    expect(text(show("normal", { month: "2024-01" }))).toContain(
      "December 2025 in review",
    );
    expect(show("normal")).toContain(
      'href="/transactions?start=2025-12-01&amp;end=2026-01-01"',
    );
    expect(show("normal", { onOpen: none })).toContain('href="/transactions"');
  });

  it("explains an empty review", () => {
    const html = show("empty");
    expect(text(html)).toContain("Your first review comes when a month");
    expect(html).not.toContain("$");
  });

  it("never rounds something kept to nothing", () => {
    const small = recaps("normal")!;
    small.months[0].percent = "0.31";
    expect(text(show("normal", { recaps: small }))).toContain(
      "under 1% of income",
    );
  });
});
