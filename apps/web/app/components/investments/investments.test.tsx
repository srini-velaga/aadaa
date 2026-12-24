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
    expect(text).toContain("Account value as of 2026-01-01");
    expect(text).toContain("Positions and cash as of 2025-12-31");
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
      "Cedar Bond Unpriced. No price was reported. Quantity 0.1234567890123456789 Price Unavailable Value Unavailable Share Unavailable",
    );
    expect(text).not.toContain("Sold Fund");
  });

  it("preserves large amounts and sub-cent price digits", () => {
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
    const exact = "$9,007,199,254,740,993.123456789";
    expect(text).toContain(`Reported account value ${exact}`);
    expect(text).toContain(`Price ${exact}`);
    expect(text).toContain(`Value ${exact} Share 100.0%`);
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
});
