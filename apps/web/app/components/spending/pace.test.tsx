import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { accounts, pace } from "../../preview/pace/fixtures";
import { beside, PaceScene } from "./pace";

const text = (html: string) => html.replace(/<[^>]+>/g, "");
const show = (name: string, props = {}) =>
  render(<PaceScene pace={pace(name)!} accounts={accounts} {...props} />);

describe("spending beside the usual pace", () => {
  it("shows both amounts, the difference and the day", () => {
    const html = show("below");
    expect(html).toMatch(/<h2[^>]*>Spent by Dec 18, 2026<\/h2>/);
    expect(text(html)).toContain("$2,140.00$320.00 below the usual $2,460.00");
    expect(html).toContain(
      'aria-valuetext="Dec 18, 2026, $2,140.00 spent, $320.00 below the usual $2,460.00"',
    );
    expect(text(show("above"))).toContain(
      "$3,080.00$620.00 above the usual $2,460.00",
    );
    expect(text(show("first"))).toContain("The same as the usual $1,500.00");
  });

  it("names the months it comes from and lists every day exactly", () => {
    const html = show("below");
    expect(html).toContain(
      "Usual is the middle of 3 full months, September to November 2026.",
    );
    expect(text(html)).toContain("October 2026$2,700.00$3,410.50");
    expect(text(html)).toContain("Dec 18, 2026$2,140.00$2,460.00");
    // Nothing is said about days to come.
    expect(text(html)).toContain("Dec 19, 2026–$2,460.00");
  });

  it("keeps every digit in the tables", () => {
    const exact = pace("below")!;
    exact.days[17].spent = "2140.005";
    exact.months[0] = {
      ...exact.months[0],
      by_now: "2460.125",
      total: "3.4567",
    };
    const html = text(render(<PaceScene pace={exact} accounts={accounts} />));
    expect(html).toContain("Dec 18, 2026$2,140.005$2,460.00");
    expect(html).toContain("November 2026$2,460.125$3.4567");
  });

  it("opens the transactions from the first until that day", () => {
    expect(show("below")).toContain(
      'href="/transactions?start=2026-12-01&amp;end=2026-12-19"',
    );
    expect(show("below", { onOpen: () => {} })).toContain(
      'href="/transactions"',
    );
  });

  it("keeps the amount without enough months to compare", () => {
    const html = text(show("new"));
    expect(html).toContain("$2,140.00No usual pace yet");
    expect(html).toContain(
      "Your usual pace starts in February 2027. It takes 3 full months, and there is 1 so far.",
    );
    expect(show("new")).not.toContain(">Usual</span>");
  });

  it("says which account holds the comparison back", () => {
    expect(text(show("behind"))).toContain(
      "Nothing newer is known from Synthetic travel card, so the comparison ends there.",
    );
    const html = show("unknown");
    expect(text(html)).toContain(
      "Spent in December 2026UnavailableNo comparison yet",
    );
    expect(text(html)).toContain(
      "Nothing is known yet about this month from Synthetic travel card. Archive an account that you no longer use.",
    );
    expect(text(html)).not.toContain("once an account has posted");
    expect(text(html)).not.toContain("Your usual pace starts");
    expect(html).not.toContain('role="slider"');
  });

  it("asks for nothing while the month has just begun", () => {
    const early = { ...pace("unknown")!, as_of: "2026-12-01T00:30:00Z" };
    const html = render(<PaceScene pace={early} accounts={accounts} />);
    expect(html).toContain("Nothing is known yet about this month");
    expect(html).not.toContain("Archive an account");
  });

  it("says when transactions may be missing", () => {
    const sentence = "Some bank transactions could not be saved";
    expect(show("above")).toContain(sentence);
    expect(show("below")).not.toContain(sentence);
  });

  it("explains an empty month and never calls it zero", () => {
    const html = show("empty");
    expect(text(html)).toContain("once an account has posted transactions");
    expect(html).not.toContain("$0");
    expect(html).not.toContain("View data");
  });

  it("announces loading only where it waits", () => {
    expect(render(<PaceScene />)).toContain('role="status"');
    expect(render(<PaceScene announce={false} />)).not.toContain(
      'role="status"',
    );
  });

  it("compares nothing without both amounts", () => {
    const [day] = pace("new")!.days;
    expect(beside(day)).toBeNull();
  });
});
