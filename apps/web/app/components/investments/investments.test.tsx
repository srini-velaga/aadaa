import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Investments } from "./index";
import { syntheticInvestments as data } from "./investments.fixtures";

function render(snapshot = data) {
  return renderToStaticMarkup(<Investments state="ready" data={snapshot} />);
}

function content(html: string) {
  return html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
}

describe("Investments", () => {
  it("keeps reported value separate and matches allocation shares including cash", () => {
    const html = render();
    const text = content(html);
    expect(text).toContain("Reported account value $500.00");
    expect(text).toContain("Account value as of Jan 1, 2026");
    expect(text).toContain("Positions and cash as of Dec 31, 2025");
    expect(html).toContain('dateTime="2026-01-01"');
    expect(html).toContain('dateTime="2025-12-31"');
    expect(text).toContain("Valued holdings cover 80.0%");
    expect(text).not.toMatch(/return|gain|performance|profit|\$900\.00/i);
    const list = content(html.split("<ul")[1]);
    expect(list).toContain(
      "Quantity 3 Price $100.00 Value $300.00 Share 75.0%",
    );
    expect(list).toContain("Value $50.00 Share 12.5%");
    expect(list).toContain("Cash Value $50.00 Share 12.5%");
    expect(content(html.split("<tbody>")[1])).toContain("$300.00 75.0%");
  });

  it("keeps unpriced quantities exact and excludes sold positions from both views", () => {
    const text = content(render());
    expect(text).toContain(
      "Cedar Bond Unpriced. There is no price we can use. Quantity 0.1234567890123456789 Price Unavailable Value Unavailable Share Unavailable",
    );
    expect(text).not.toContain("Sold Fund");
  });

  it("preserves every digit before the cents and sub-cent price digits", () => {
    const amount = "9007199254740993.123456789";
    const text = content(
      render({
        ...data,
        accountValue: amount,
        positions: [
          {
            ...data.positions[0],
            quantity: "1",
            price: { amount, currency: "USD" },
            value: { amount, currency: "USD" },
          },
        ],
        cash: "0",
      }),
    );
    const whole = "$9,007,199,254,740,993";
    expect(text).toContain(`Reported account value ${whole}.123456789`);
    expect(text).toContain(`Price ${whole}.123457`);
    expect(text).toContain(`Value ${whole}.12 Share 100.0%`);
  });

  it("rounds values that were worked out from a price", () => {
    const position = (
      id: string,
      quantity: string,
      each: string,
      all: string,
    ) => ({
      ...data.positions[0],
      security_id: id,
      quantity,
      price: { amount: each, currency: "USD" },
      value: { amount: all, currency: "USD" },
    });
    const text = content(
      render({
        ...data,
        accountValue: "1306.29",
        positions: [
          position("a", "3", "3.333333333333", "9.999999999999"),
          position("b", "10.5", "123.456", "1296.2880"),
        ],
        cash: null,
      }),
    );
    expect(text).toContain("Price $3.333333 Value $10.00 Share");
    expect(text).toContain("Price $123.456 Value $1,296.29 Share");
    expect(text).toContain("Valued holdings cover 100.0%");
    expect(text).not.toContain("9.99");
    const low = position("d", "1000000", "0.0000045", "4.5000000");
    expect(content(render({ ...data, positions: [low] }))).toContain(
      "Price $0.0000045 Value $4.50 Share",
    );
    const longer = position("f", "10000", "0.000123456789", "1.23456789");
    expect(content(render({ ...data, positions: [longer] }))).toContain(
      "Price $0.000123457 Value $1.23 Share",
    );
    const high = position("g", "1", "123456.7891234", "123456.7891234");
    expect(content(render({ ...data, positions: [high] }))).toContain(
      "Price $123,456.789123 Value $123,456.79 Share",
    );
    const short = position("e", "-3", "3.333333333333", "-9.999999999999");
    expect(content(render({ ...data, positions: [short] }))).toContain(
      "Price $3.333333 Value -$10.00 Share",
    );
    // Something that is worth a little never reads as nothing.
    const little = position("c", "1", "0.00000012", "0.00000012");
    expect(content(render({ ...data, positions: [little] }))).toContain(
      "Price $0.00000012 Value $0.00000012 Share",
    );
  });

  it("does not substitute the valued total when the account value is unknown", () => {
    const text = content(
      render({ ...data, accountValue: null, accountAsOf: null }),
    );
    expect(text).toContain("Reported account value Unavailable");
    expect(text).toContain("cover is unknown");
    expect(text).toContain("Share 75.0%");
    expect(text).not.toContain("Account value as of");
  });

  it("does not call an account empty when cash is unreported", () => {
    const text = content(render({ ...data, positions: [], cash: null }));
    expect(text).toContain(
      "No positions were reported. Cash was not reported.",
    );
    expect(text).not.toMatch(/holds nothing|\$0\.00/);
  });

  it("keeps signed cash and omits percentages for a nonpositive total", () => {
    expect(content(render({ ...data, cash: "-100" }))).toContain(
      "Cash Value -$100.00 Share -40.0%",
    );
    expect(content(render({ ...data, cash: "-350" }))).toContain(
      "Cash Value -$350.00 Share Unavailable",
    );
  });

  it("excludes unsupported currency and missing cash without assuming zero", () => {
    const text = content(
      render({
        ...data,
        positions: [
          {
            ...data.positions[0],
            status: "unsupported",
            share: null,
            price: { amount: "100", currency: "EUR" },
            value: { amount: "300", currency: "EUR" },
          },
        ],
        cash: null,
      }),
    );
    expect(text).toContain(
      "Unsupported currency (EUR) Quantity 3 Price €100.00 Value Unavailable Share Unavailable",
    );
    expect(text).toContain("Cash Cash was not reported. Value Unavailable");
    expect(text).toContain("cover 0.0%");
  });

  it.each([
    ["loading", "Loading investments…"],
    ["empty", "No holdings yet"],
    ["failed", "Investments could not be loaded."],
  ] as const)("shows the %s state", (state, message) => {
    const html = renderToStaticMarkup(<Investments state={state} />);
    expect(html).toContain(message);
    expect(html).not.toContain("Allocation");
  });

  it.each([
    ["JPY", "999.999999999999", "¥1,000 Share"],
    ["KWD", "9.99949", "KWD 9.999 Share"],
  ])("rounds to the digits of %s", (currency, amount, expected) => {
    const money = { amount, currency };
    const positions = [{ ...data.positions[0], price: money, value: money }];
    const text = content(render({ ...data, currency, positions }));
    expect(text.replace(/\u00a0/g, " ")).toContain(`Value ${expected}`);
  });
});
