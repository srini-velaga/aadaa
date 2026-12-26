import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Investments } from "./index";
import { syntheticInvestments as data } from "./investments.fixtures";

function render(snapshot = data) {
  return renderToStaticMarkup(
    <Investments state="ready" name="Brokerage" data={snapshot} />,
  );
}

function content(html: string) {
  // A figure in the headline has its cents in an element of their own.
  return html
    .replace(/<span class="text-\[0\.5em\]">/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ");
}

/** The cells of the table, without the copies of them for phones. */
function row(html: string, name: string) {
  const found = html
    .split("<tr")
    .find((part) => part.includes(`>${name}</h4>`))!
    .split("</tr>")[0];
  return found
    .replace(/<(p|span) aria-hidden="true"[^>]*>.*?<\/\1>/g, "")
    .split("<td")
    .slice(1)
    .map((cell) => content("<td" + cell).trim());
}

const names = (html: string) =>
  [...html.matchAll(/<h4[^>]*>([^<]*)<\/h4>/g)].map(([, name]) => name);

describe("Investments", () => {
  it("keeps the reported value apart from what the shares are of", () => {
    const html = render();
    const text = content(html);
    expect(text).toContain("Brokerage $500.00");
    expect(text).toContain("Reported account value, Jan 1, 2026");
    expect(text).toContain("Positions and cash as of Dec 31, 2025 , in USD");
    expect(html).toContain('dateTime="2026-01-01"');
    expect(html).toContain('dateTime="2025-12-31"');
    expect(text).toContain("How much has a price 80.0%");
    expect(text).toContain("$400.00 of the $500.00 that was reported.");
    expect(text).not.toMatch(/return|gain|performance|profit|\$900\.00/i);
  });

  it("lists positions by their value, then cash, then what has no price", () => {
    const html = render();
    const [maple, ...rest] = names(html);
    expect(maple).toContain("Maple International");
    expect(rest).toEqual(["Birch Solar", "Cash", "Cedar Bond"]);
    expect(row(html, maple).slice(1)).toEqual([
      "3",
      "$100.00",
      "$300.00",
      "75.0%",
    ]);
    expect(row(html, "Birch Solar").at(-1)).toBe("12.5%");
    expect(row(html, "Cash").slice(1)).toEqual(["", "", "$50.00", "12.5%"]);
  });

  it("is a slider over the fields that starts at the account value", () => {
    const html = render();
    expect(html).toMatch(/<div role="slider"[^>]*aria-valuemin="0"/);
    expect(html).toContain('aria-valuemax="3"');
    expect(html).toContain('aria-valuenow="0"');
    expect(html).toContain('aria-valuetext="Brokerage: $500.00"');
    expect(html.match(/data-part="field"/g)).toHaveLength(3);
  });

  it("gives the smallest positions one gray field together", () => {
    const positions = [6, 5, 4, 3, 2, 1].map((value) => ({
      ...data.positions[0],
      security_id: `${value}`,
      name: `Fund ${value}`,
      value: { amount: `${value}.10`, currency: "USD" },
    }));
    const html = render({ ...data, positions });
    expect(html.match(/data-part="field"/g)).toHaveLength(6);
    expect(content(html)).toContain("2 more 4.5% Cash");
    // Both squares and the field have its color.
    expect(html.match(/(fill|bg)-stone/g)).toHaveLength(3);
    const five = render({ ...data, positions: positions.slice(0, 5) });
    expect(content(five)).toContain("Fund 2 3.0% Cash");
    expect(content(five)).not.toContain("1 more");
  });

  it("keeps unpriced quantities exact and leaves sold positions out", () => {
    const html = render();
    expect(row(html, "Cedar Bond")).toEqual([
      "Cedar Bond Unpriced. There is no price we can use.",
      "0.1234567890123456789",
      "Unavailable",
      "Unavailable",
      "Unavailable",
    ]);
    const text = content(html);
    expect(text).toContain(
      "Cedar Bond has no price we can use, so it is not in the shares.",
    );
    expect(text).not.toContain("Sold Fund");
  });

  it("preserves every digit before the cents and sub-cent price digits", () => {
    const amount = "9007199254740993.123456789";
    const html = render({
      ...data,
      accountValue: amount,
      positions: [
        {
          ...data.positions[1],
          quantity: "1",
          price: { amount, currency: "USD" },
          value: { amount, currency: "USD" },
        },
      ],
      cash: "0",
    });
    const whole = "$9,007,199,254,740,993";
    expect(content(html)).toContain(`Brokerage ${whole}.12`);
    expect(row(html, "Birch Solar").slice(2)).toEqual([
      `${whole}.123457`,
      `${whole}.12`,
      "100.0%",
    ]);
  });

  it("rounds values that were worked out from a price", () => {
    const cells = (quantity: string, each: string, all: string) => {
      const html = render({
        ...data,
        positions: [
          {
            ...data.positions[1],
            quantity,
            price: { amount: each, currency: "USD" },
            value: { amount: all, currency: "USD" },
          },
        ],
      });
      return row(html, "Birch Solar").slice(2, 4);
    };
    for (const [quantity, each, all, price, value] of [
      ["3", "3.333333333333", "9.999999999999", "$3.333333", "$10.00"],
      ["10.5", "123.456", "1296.2880", "$123.456", "$1,296.29"],
      ["1000000", "0.0000045", "4.5000000", "$0.0000045", "$4.50"],
      ["10000", "0.000123456789", "1.23456789", "$0.000123457", "$1.23"],
      [
        "1",
        "123456.7891234",
        "123456.7891234",
        "$123,456.789123",
        "$123,456.79",
      ],
      ["-3", "3.333333333333", "-9.999999999999", "$3.333333", "-$10.00"],
      // Something that is worth a little never reads as nothing.
      ["1", "0.00000012", "0.00000012", "$0.00000012", "$0.00000012"],
    ])
      expect(cells(quantity, each, all)).toEqual([price, value]);
  });

  it("does not substitute the valued total when the account value is unknown", () => {
    const html = render({ ...data, accountValue: null, accountAsOf: null });
    const text = content(html);
    expect(text).toContain(
      "Brokerage Unavailable The account value was not reported",
    );
    expect(text).toContain("cover is unknown");
    expect(row(html, "Birch Solar").at(-1)).toBe("12.5%");
    expect(text).not.toContain("$400.00");
  });

  it("says when the prices come to more than what was reported", () => {
    const text = content(render({ ...data, accountValue: "250.00" }));
    expect(text).toContain(
      "160.0% $400.00 has a price, more than the $250.00 that was reported.",
    );
  });

  it("compares the prices with the reported value in cents", () => {
    const [position] = data.positions;
    const value = { amount: "133256.2095", currency: "USD" };
    const text = content(
      render({
        ...data,
        accountValue: value.amount,
        positions: [{ ...position, value }],
        cash: "0",
      }),
    );
    expect(text).toContain(
      "100.0% $133,256.21 of the $133,256.21 that was reported.",
    );
  });

  it("counts cash in cents too", () => {
    const text = content(
      render({ ...data, accountValue: "1.004", positions: [], cash: "1.004" }),
    );
    expect(text).toContain("100.0% $1.00 of the $1.00 that was reported.");
  });

  it("does not call an account empty when cash is unreported", () => {
    const html = render({ ...data, positions: [], cash: null });
    const text = content(html);
    expect(text).toContain(
      "No positions were reported. Cash was not reported.",
    );
    expect(text).not.toMatch(/holds nothing|\$0\.00/);
    expect(html).not.toMatch(/role="slider"|<table/);
  });

  it("keeps signed cash and omits shares for a nonpositive total", () => {
    const owed = render({ ...data, cash: "-100" });
    expect(row(owed, "Cash").slice(3)).toEqual(["-$100.00", "-40.0%"]);
    expect(content(owed)).toContain("Cash is below zero. It has no field");
    expect(owed.match(/data-part="field"/g)).toHaveLength(2);
    const none = render({ ...data, cash: "-350" });
    expect(row(none, "Cash").slice(3)).toEqual(["-$350.00", "Unavailable"]);
    expect(content(none)).toContain("Shares are left out because");
    expect(none).not.toContain('role="slider"');
  });

  it("excludes unsupported currency and missing cash without assuming zero", () => {
    const html = render({
      ...data,
      positions: [
        {
          ...data.positions[1],
          status: "unsupported",
          share: null,
          price: { amount: "100", currency: "EUR" },
          value: { amount: "200", currency: "EUR" },
        },
      ],
      cash: null,
    });
    expect(row(html, "Birch Solar")).toEqual([
      "Birch Solar Unsupported currency (EUR)",
      "2",
      "€100.00",
      "Unavailable",
      "Unavailable",
    ]);
    expect(row(html, "Cash")).toEqual([
      "Cash Cash was not reported.",
      "",
      "",
      "Unavailable",
      "Unavailable",
    ]);
    const text = content(html);
    expect(text).toContain("How much has a price 0.0%");
    expect(text).toContain("$0.00 of the $500.00 that was reported.");
    expect(text).toContain("Birch Solar is priced in another currency");
  });

  it.each([
    ["loading", "Loading investments…"],
    ["empty", "No holdings yet"],
    ["failed", "Investments could not be loaded."],
  ] as const)("shows the %s state", (state, message) => {
    const html = renderToStaticMarkup(<Investments state={state} />);
    expect(html).toContain(message);
    expect(html).not.toMatch(/role="slider"|\$/);
  });

  it.each([
    ["JPY", "999.999999999999", "¥1,000"],
    ["KWD", "9.99949", "KWD 9.999"],
  ])("rounds to the digits of %s", (currency, amount, expected) => {
    const money = { amount, currency };
    const positions = [{ ...data.positions[1], price: money, value: money }];
    const html = render({ ...data, currency, positions });
    expect(row(html, "Birch Solar")[3].replace(/\u00a0/g, " ")).toBe(expected);
  });
});
