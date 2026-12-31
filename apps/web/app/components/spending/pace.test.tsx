import { renderToStaticMarkup as render } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { accounts, pace } from "../../preview/pace/fixtures";
import { breakdown } from "../../preview/pace/cash";
import { beside, isDrawn, PaceScene } from "./pace";

const text = (html: string) => html.replace(/<[^>]+>/g, "");
const show = (name: string, props = {}) =>
  render(<PaceScene pace={pace(name)!} accounts={accounts} {...props} />);

describe("spending beside the usual pace", () => {
  it("shows both amounts, the difference and the day", () => {
    const html = show("below");
    expect(html).toMatch(/<h2[^>]*>Spent through Dec 18<\/h2>/);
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

  it("shows what was spent alone without enough months to compare", () => {
    const html = show("new");
    expect(text(html)).toContain("Spent through Dec 18$2,140.00Use the arrow");
    expect(text(html)).toContain(
      "Your usual pace starts in February 2027. It takes 3 full months, and there is 1 so far.",
    );
    expect(html).not.toContain("Usual spending");
    expect(html).toContain('role="slider"');
  });

  it("draws nothing for a few purchases, unless there is a usual pace", () => {
    expect(isDrawn(pace("two-days")!)).toBe(false);
    expect(isDrawn(pace("flat")!)).toBe(false);
    expect(isDrawn(pace("new")!)).toBe(true);
    expect(isDrawn(pace("first")!)).toBe(true);
    expect(isDrawn(pace("unknown")!)).toBe(false);
    // Money that came back changes the amount too.
    const refund = pace("two-days")!;
    refund.days[20] = { ...refund.days[20], spent: "-5.00" };
    expect(isDrawn(refund)).toBe(true);
    const html = show("two-days");
    expect(text(html)).toContain("Spent through Dec 30$53.60");
    expect(html).not.toContain('role="slider"');
  });

  it("says beside the amount what it does not cover", () => {
    const [period] = breakdown("two-days", "month").periods;
    const html = text(show("two-days", { period, silent: [accounts[0].id] }));
    expect(html).toContain(
      "$53.60Activity from Synthetic checking starts Dec 29.No activity yet from Synthetic travel card.",
    );
    expect(text(show("growing", { silent: ["a", "b", "c"] }))).toContain(
      "No activity yet from 3 accounts.",
    );
  });

  it("crosses the usual pace with a contrasting line on both sides", () => {
    const html = show("repair");
    expect(text(html)).toContain(
      "$2,840.80$380.80 above the usual $2,460.00Usual spending",
    );
    expect(html).toMatch(/data-part="usual-sky"[^>]*class="stroke-ink"/);
    expect(html).toMatch(/data-part="usual-hill"[^>]*class="stroke-peach"/);
  });

  it("says which account holds the comparison back", () => {
    const behind = text(show("behind", { silent: [accounts[0].id] }));
    expect(behind).toContain(
      "Nothing newer is known from Synthetic travel card.",
    );
    expect(behind).not.toContain("No activity yet");
    // Heard from two days ago, which is no news, and still without activity.
    const recent = {
      ...pace("behind")!,
      as_of: pace("behind")!.through + "T23:00:00Z",
    };
    expect(
      text(
        render(
          <PaceScene
            pace={recent}
            silent={[accounts[0].id]}
            accounts={accounts}
          />,
        ),
      ),
    ).toContain("No activity yet from Synthetic travel card.");
    const html = show("unknown");
    expect(text(html)).toContain(
      "Spent in December 2026UnavailableNothing is known yet about this month from Synthetic travel card. Archive an account that you no longer use.",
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
    expect(html).not.toContain("How we compare");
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
