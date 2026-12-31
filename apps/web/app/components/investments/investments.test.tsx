import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Investments } from "./index";
import {
  brokerage,
  missingPrice,
  portfolio,
  singleHolding,
  syntheticInvestments as data,
} from "./investments.fixtures";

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

const row = (html: string, name: string) =>
  html
    .split("<li")
    .slice(1)
    .find((part) => part.includes(`>${name}</span>`))!;

/** What a row shows while it is closed. */
const shown = (html: string, name: string) =>
  content(
    row(html, name)
      .split(/<summary[^>]*>/)[1]
      .split("</summary>")[0],
  );

/** What opens below it. */
const details = (html: string, name: string) =>
  content(row(html, name).split("</summary>")[1].split("</li>")[0]);

const names = (html: string) =>
  [
    ...html.matchAll(
      /<span class="block font-semibold wrap-anywhere">([^<]*)<\/span>/g,
    ),
  ].map(([, name]) => name);

describe("Investments", () => {
  it("keeps the reported value apart from what the shares are of", () => {
    const html = render();
    const text = content(html);
    expect(text).toContain("Brokerage value $500.00");
    expect(text).toContain("Reported account value · Jan 1, 2026");
    expect(text).toContain("As of Dec 31, 2025");
    expect(html).toContain('dateTime="2026-01-01"');
    expect(html).toContain('dateTime="2025-12-31"');
    expect(text).toContain(
      "1 holding has no price we can use. The chart covers $400.00 of priced holdings.",
    );
    expect(text).toContain("Shares of priced holdings $400.00");
    expect(text).toContain(
      "$400.00 of the $500.00 that was reported has a price, which is 80.0%.",
    );
    expect(text).toContain("The $100.00 between them is not an estimate");
    expect(text).not.toMatch(/return|gain|performance|profit|\$900\.00/i);
  });

  it("lists positions by their value, then cash, then what has no price", () => {
    const html = render();
    const [maple, ...rest] = names(html);
    expect(maple).toContain("Maple International");
    expect(rest).toEqual(["Birch Solar", "Cash", "Cedar Bond"]);
    expect(shown(html, maple)).toMatch(/3 units 75\.0% \$300\.00/);
    expect(details(html, maple)).toContain("Price per unit $100.00");
    expect(shown(html, "Birch Solar")).toContain("12.5% $50.00");
    expect(shown(html, "Cash")).toContain("12.5% $50.00");
  });

  it("is a slider over the fields that starts at the account value", () => {
    const html = render();
    expect(html).toMatch(/<div role="slider"[^>]*aria-valuemin="0"/);
    expect(html).toContain('aria-valuemax="3"');
    expect(html).toContain('aria-valuenow="0"');
    expect(html).toContain('aria-valuetext="Brokerage value: $500.00"');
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
    expect(shown(html, "Cedar Bond")).toMatch(
      /0\.1234567890123456789 units.*No share.*Unpriced/,
    );
    expect(shown(html, "Cedar Bond")).not.toMatch(/[%$]/);
    expect(details(html, "Cedar Bond")).toMatch(
      /Units 0\.1234567890123456789 Price per unit Unavailable Holding value Unavailable There is no price/,
    );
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
    expect(content(html)).toContain(`Brokerage value ${whole}.12`);
    expect(details(html, "Birch Solar")).toContain(
      `Units 1 Price per unit ${whole}.123457 Holding value ${whole}.12`,
    );
  });

  it("rounds values that were worked out from a price", () => {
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
    ]) {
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
      expect(details(html, "Birch Solar")).toContain(
        `Units ${quantity} Price per unit ${price} Holding value ${value} `,
      );
    }
  });

  it("does not substitute the valued total when the account value is unknown", () => {
    const html = render({ ...data, accountValue: null, accountAsOf: null });
    const text = content(html);
    expect(text).toContain(
      "Brokerage value Unavailable The account value was not reported",
    );
    expect(text).toContain("these holdings cover is unknown");
    expect(shown(html, "Birch Solar")).toContain("12.5%");
    expect(text).not.toContain("between them");
  });

  it("says when the prices come to more than what was reported", () => {
    const text = content(render({ ...data, accountValue: "250.00" }));
    expect(text).toContain(
      "$400.00 has a price, more than the $250.00 that was reported.",
    );
    expect(text).not.toContain("between them");
  });

  it("compares the prices with the reported value in cents", () => {
    const [position] = data.positions;
    for (const [amount, positions, cash] of [
      ["133256.2095", [position], "0"],
      ["1.004", [], "1.004"],
    ] as const) {
      const value = { amount, currency: "USD" };
      const text = content(
        render({
          ...data,
          accountValue: amount,
          positions: positions.map((held) => ({ ...held, value })),
          cash,
        }),
      );
      expect(text).not.toMatch(/Why do|What is missing|has a price/);
    }
  });

  it("does not call an account empty when cash is unreported", () => {
    const html = render({ ...data, positions: [], cash: null });
    const text = content(html);
    expect(text).toContain(
      "No positions were reported. Cash was not reported.",
    );
    expect(text).not.toMatch(/holds nothing|\$0\.00/);
    expect(html).not.toMatch(/role="slider"|<li/);
  });

  it("keeps signed cash and omits shares for a nonpositive total", () => {
    const owed = render({ ...data, cash: "-100" });
    expect(shown(owed, "Cash")).toContain("-40.0% -$100.00");
    expect(content(owed)).toContain("Cash is below zero. It has no field");
    // The fields are of more than that sum.
    expect(content(owed)).not.toContain("The chart covers");
    expect(owed.match(/data-part="field"/g)).toHaveLength(2);
    const none = render({ ...data, cash: "-350" });
    expect(shown(none, "Cash")).toMatch(/No share -\$350\.00/);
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
    expect(shown(html, "Birch Solar")).toMatch(/No share Unavailable/);
    expect(details(html, "Birch Solar")).toContain(
      "Price per unit €100.00 Holding value €200.00, not counted It is priced in EUR",
    );
    expect(shown(html, "Cash")).toMatch(/No share Not reported/);
    const text = content(html);
    expect(text).toContain("$0.00 of the $500.00 that was reported");
    expect(text).toContain("Birch Solar is priced in another currency");
  });

  it("leaves out a picture that would have one part or none", () => {
    const one = render(singleHolding);
    expect(content(one)).toContain("Reported by Alder Invest · Dec 30, 2025");
    expect(content(one)).toContain("100% in US stocks");
    const none = render({
      ...brokerage,
      holdingsAsOf: null,
      positions: [],
      cash: null,
    });
    expect(content(none)).toContain("Brokerage value $12,000.00");
    expect(content(none)).toContain(
      "Alder Invest reported a balance without a list of holdings.",
    );
    for (const html of [one, none]) {
      expect(html).not.toMatch(/role="slider"|data-part="field"/);
      expect(html).toContain("hills-sun");
      expect(
        html.split("hills-birds")[1].split("</svg>")[0].match(/<path/g),
      ).toHaveLength(2);
    }
  });

  it("never gives the gap of a missing price to that holding", () => {
    const html = render(missingPrice);
    const text = content(html);
    expect(text).toContain("Brokerage value $12,000.00");
    expect(text).toContain("The chart covers $10,800.00 of priced holdings.");
    expect(text).toContain("The $1,200.00 between them is not an estimate");
    expect(shown(html, "Real estate")).toMatch(/15 units.*No share.*Unpriced/);
    expect(row(html, "Real estate")).not.toMatch(/[%$]\d|1,200/);
    expect(shown(html, "US stocks")).toContain("55.6% $6,000.00");
  });

  it("shows several accounts as one list", () => {
    const html = renderToStaticMarkup(
      <Investments state="ready" name="Portfolio" data={portfolio} />,
    );
    const text = content(html);
    expect(text).toContain("Portfolio value $33,000.00");
    expect(text).toContain("2 accounts · Reported balances · Dec 30, 2025");
    expect(text).toContain("Allocation Including cash");
    expect(text).not.toMatch(/Why do|What is missing/);
    expect(names(html)).toEqual([
      "Target date fund",
      "US stocks",
      "Bonds",
      "International stocks",
      "Real estate",
      "Cash",
    ]);
    expect(shown(html, "Bonds")).toMatch(
      /2 accounts.*70 units.*12\.7% \$4,200/,
    );
    expect(shown(html, "US stocks")).toContain("Brokerage");
    expect(details(html, "Bonds")).toBe(
      " Brokerage 30 units at $60.00 · Dec 30, 2025 $1,800.00" +
        " Retirement 40 units at $60.00 · Dec 30, 2025 $2,400.00" +
        " Units together 70 Price per unit $60.00 Holding value $4,200.00 ",
    );
    expect(shown(html, "Cash")).toMatch(/2 accounts.*3\.6% \$1,200\.00/);
    expect(details(html, "Cash")).toContain(
      "Brokerage Dec 30, 2025 $600.00 Retirement Dec 30, 2025 $600.00",
    );
  });

  it("names what a total of several accounts leaves out", () => {
    const [first, second] = portfolio.portfolio.accounts;
    const html = renderToStaticMarkup(
      <Investments
        state="ready"
        name="Portfolio"
        data={{
          ...portfolio,
          accountValue: "12000.00",
          portfolio: {
            ...portfolio.portfolio,
            accounts: [
              first,
              { ...second, status: "no_value", account_value: null },
              {
                ...second,
                account_id: "euro",
                name: "Abroad",
                currency: "EUR",
                status: "unsupported",
              },
            ],
          },
        }}
      />,
    );
    const text = content(html);
    expect(text).toContain("1 of 3 accounts · Reported balances");
    expect(text).toContain(
      "Retirement has no reported value, so the total leaves it out. Abroad is in another currency",
    );
    expect(text).toContain("these holdings cover is unknown");
  });

  it("does not call a total empty when no position was reported", () => {
    const [first, second] = portfolio.portfolio.accounts;
    const text = content(
      renderToStaticMarkup(
        <Investments
          state="ready"
          name="Portfolio"
          data={{
            ...portfolio,
            positions: [],
            cash: "0",
            portfolio: {
              ...portfolio.portfolio,
              accounts: [first, { ...second, holdings_as_of: null }],
              cash: [{ ...portfolio.portfolio.cash[0], amount: "0" }],
            },
          }}
        />,
      ),
    );
    expect(text).toContain("Retirement has no list of holdings.");
    expect(text).toContain("No positions were reported, and cash is $0.00.");
    expect(text).not.toContain("holds nothing");
  });

  it("denies no list that an account in another currency has", () => {
    const text = content(
      renderToStaticMarkup(
        <Investments
          state="ready"
          name="Portfolio"
          data={{
            ...portfolio,
            accountValue: null,
            holdingsAsOf: null,
            positions: [],
            cash: null,
            portfolio: {
              cash: [],
              cashUnavailable: [],
              accounts: portfolio.portfolio.accounts.map((account) => ({
                ...account,
                currency: "CAD",
                status: "unsupported",
              })),
            },
          }}
        />,
      ),
    );
    expect(text).toContain("Nothing here is in US dollars.");
    expect(text).not.toContain("No complete list");
  });

  it("does not call cash a part of an unknown value", () => {
    const html = render({ ...brokerage, accountValue: null });
    expect(details(html, "Cash")).not.toContain("part of the reported value");
  });

  it("claims no full balance for accounts that it leaves out", () => {
    const text = content(
      renderToStaticMarkup(
        <Investments
          state="ready"
          name="Portfolio"
          data={{
            ...portfolio,
            accountValue: "500.00",
            holdingsAsOf: null,
            positions: [],
            cash: null,
            portfolio: {
              cash: [],
              cashUnavailable: [],
              accounts: portfolio.portfolio.accounts.map((account, index) =>
                index
                  ? { ...account, currency: "EUR", status: "unsupported" }
                  : { ...account, holdings_as_of: null },
              ),
            },
          }}
        />,
      ),
    );
    expect(text).toContain("Retirement is in another currency");
    expect(text).toContain(
      "The total is made of balances that were reported without a list of holdings.",
    );
  });

  it("does not call cash zero that one of the accounts did not report", () => {
    const text = content(
      renderToStaticMarkup(
        <Investments
          state="ready"
          name="Portfolio"
          data={{
            ...portfolio,
            positions: [],
            cash: "0",
            portfolio: {
              ...portfolio.portfolio,
              cash: [{ ...portfolio.portfolio.cash[0], amount: "0" }],
              cashUnavailable: [portfolio.portfolio.accounts[1].account_id],
            },
          }}
        />,
      ),
    );
    expect(text).toContain(
      "No positions were reported. Retirement did not report its cash.",
    );
    expect(text).not.toContain("cash is $0.00");
  });

  it("speaks of no chart when debt outweighs the holdings", () => {
    const html = render({ ...brokerage, cash: "-20000" });
    expect(html).not.toContain('data-part="field"');
    expect(content(html)).not.toMatch(/The chart covers|has a price\./);
    expect(content(html)).toContain("Shares are left out");
  });

  it("compares in cents of each account, as the accounts report them", () => {
    const fund = portfolio.positions.find(({ name }) => name === "Bonds")!;
    const each = { amount: "10.005", currency: "USD" };
    const text = content(
      renderToStaticMarkup(
        <Investments
          state="ready"
          name="Portfolio"
          data={{
            ...portfolio,
            // Exactly the sum of 10.0101 twice, which rounds up only once.
            accountValue: "20.0202",
            positions: [
              {
                ...fund,
                quantity: "2",
                price: each,
                value: { ...each, amount: "20.010" },
                parts: fund.parts!.map((part) => ({
                  ...part,
                  quantity: "1",
                  price: each,
                  value: each,
                })),
              },
            ],
            cash: "0.00",
            portfolio: {
              ...portfolio.portfolio,
              accounts: portfolio.portfolio.accounts.map((account) => ({
                ...account,
                account_value: { ...account.account_value!, amount: "10.0101" },
              })),
              cash: portfolio.portfolio.cash.map((part) => ({
                ...part,
                amount: "0.00",
              })),
            },
          }}
        />,
      ),
    );
    expect(text).toContain("100% in Bonds");
    expect(text).not.toContain("Why do the amounts differ?");
    // Two parts of $10.01 are $20.02, though the exact sum is 20.010.
    expect(text).toContain("Portfolio value $20.02");
    expect(text).toContain("Holding value $20.02");
    expect(text).not.toContain("$20.01");
  });

  it("is whole when accounts were updated on different days", () => {
    const [first, second] = portfolio.portfolio.accounts;
    const text = content(
      renderToStaticMarkup(
        <Investments
          state="ready"
          name="Portfolio"
          data={{
            ...portfolio,
            portfolio: {
              ...portfolio.portfolio,
              accounts: [
                first,
                { ...second, holdings_as_of: "2025-12-29T21:00:00Z" },
              ],
            },
          }}
        />,
      ),
    );
    expect(text).toContain("Allocation Including cash");
    expect(text).toContain("As of Dec 29, 2025 to Dec 30, 2025");
    expect(text).not.toContain("What is missing?");
  });

  it("says which part of a holding is not counted", () => {
    const [bonds] = portfolio.positions.filter(({ name }) => name === "Bonds");
    const [counted, other] = bonds.parts!;
    const only = (part: object, status: "valued" | "unpriced") => ({
      ...{ ...bonds, status, quantity: counted.quantity },
      parts: [{ ...counted, ...part }],
    });
    const show = (second: Partial<typeof bonds>, part: object = {}) =>
      content(
        render({
          ...portfolio,
          positions: [
            only({}, "valued"),
            {
              ...only({ account_id: other.account_id, ...part }, "unpriced"),
              ...second,
            },
          ],
        }),
      );
    const owed = { amount: "-60", currency: "USD" };
    expect(show({ price: null, value: null })).toContain(
      "Bonds in Retirement has no price we can use",
    );
    expect(
      show(
        { status: "valued", quantity: "-1", value: owed },
        { quantity: "-1", value: owed },
      ),
    ).toContain("Bonds in Retirement is below zero.");
  });

  it("names accounts whose differences cancel out", () => {
    const [first, second] = portfolio.portfolio.accounts;
    const worth = (account: typeof first, amount: string) => ({
      ...account,
      account_value: { ...account.account_value!, amount },
    });
    const text = content(
      render({
        ...portfolio,
        portfolio: {
          ...portfolio.portfolio,
          accounts: [worth(first, "13000"), worth(second, "20000")],
        },
      }),
    );
    expect(text).toContain("Why do the amounts differ?");
    expect(text).toContain(
      "Brokerage and Retirement hold more or less than their reported balances.",
    );
  });

  it("lists cash that cancels out", () => {
    const [first, second] = portfolio.portfolio.cash;
    const text = content(
      render({
        ...portfolio,
        cash: "0.00",
        positions: [],
        portfolio: {
          ...portfolio.portfolio,
          cash: [
            { ...first, amount: "500.00" },
            { ...second, amount: "-500.00" },
          ],
        },
      }),
    );
    expect(text).not.toContain("No positions were reported");
    expect(text).toContain("Retirement Dec 30, 2025 -$500.00");
  });

  it("does not call debt missing", () => {
    const text = content(
      render({
        ...brokerage,
        accountValue: "11300.00",
        cash: "-100.00",
      }),
    );
    expect(text).toContain("What is below zero?");
    expect(text).not.toContain("What is missing?");
  });

  it("tells cash that the total leaves out", () => {
    const [first, second] = portfolio.portfolio.accounts;
    const html = renderToStaticMarkup(
      <Investments
        state="ready"
        name="Portfolio"
        data={{
          ...portfolio,
          accountValue: "21000.00",
          portfolio: {
            ...portfolio.portfolio,
            accounts: [
              { ...first, status: "no_value", account_value: null },
              second,
            ],
          },
        }}
      />,
    );
    expect(details(html, "Cash")).toContain(
      "Some of it is in an account without a reported value",
    );
  });

  it("speaks of no chart where there is none", () => {
    const whole = renderToStaticMarkup(
      <Investments inline state="ready" name="Brokerage" data={brokerage} />,
    );
    expect(content(whole)).not.toContain("100% in");
    const text = content(
      renderToStaticMarkup(
        <Investments
          inline
          state="ready"
          name="Brokerage"
          data={missingPrice}
        />,
      ),
    );
    expect(text).toContain("$10,800.00 has a price.");
    expect(text).not.toContain("The chart covers");
  });

  it("keeps each account's price and day where they differ", () => {
    const [stocks, abroad, bonds] = portfolio.positions;
    const [here, there] = bonds.parts!;
    const later = "2025-12-31T21:00:00Z";
    const [first, second] = portfolio.portfolio.accounts;
    const html = renderToStaticMarkup(
      <Investments
        state="ready"
        name="Portfolio"
        data={{
          ...portfolio,
          positions: [
            stocks,
            abroad,
            {
              ...bonds,
              price: null,
              value: { amount: "4240.00", currency: "USD" },
              parts: [
                here,
                {
                  ...there,
                  as_of: later,
                  price: { amount: "61", currency: "USD" },
                  value: { amount: "2440", currency: "USD" },
                },
              ],
            },
          ],
          portfolio: {
            ...portfolio.portfolio,
            accounts: [first, { ...second, holdings_as_of: later }],
          },
        }}
      />,
    );
    expect(details(html, "Bonds")).toMatch(
      /at \$60\.00 · Dec 30, 2025 \$1,800\.00 .* at \$61\.00 · Dec 31, 2025 \$2,440\.00 .*Price per unit Differs by account/,
    );
    expect(content(html)).toContain(
      "The holdings are from different days, Dec 30, 2025 to Dec 31, 2025.",
    );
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
    expect(details(html, "Birch Solar").replace(/\u00a0/g, " ")).toContain(
      `Holding value ${expected} `,
    );
  });
});
