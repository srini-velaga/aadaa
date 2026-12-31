import { listed } from "./source";
import { renderToReadableStream, renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import InvestmentsPage from "../../(shell)/investments/page";

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const MAPLE = "c0000000-0000-4000-8000-000000000000";
const checking = { id: "a", name: "Checking", kind: "checking" };
const fund = {
  id: "b0000000-0000-4000-8000-000000000000",
  name: "Birch",
  kind: "investment",
  institution_name: "Alder Invest",
  currency: "USD",
  balance: { amount: "500" },
  archived_at: null,
};
const report = {
  account_id: fund.id,
  currency: "USD",
  account_value: {
    amount: "500",
    as_of: "2026-01-01",
    observed_at: "2026-01-01T12:00:00Z",
  },
  holdings: null,
};

async function page(account_id?: string) {
  const stream = await renderToReadableStream(
    await InvestmentsPage({ searchParams: Promise.resolve({ account_id }) }),
  );
  await stream.allReady;
  return (await new Response(stream).text())
    .replace(/<span class="text-\[0\.5em\]">/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ");
}

it("shows loading while waiting for investment accounts", async () => {
  vi.stubGlobal("fetch", async () => Response.json([]));
  const html = renderToStaticMarkup(
    await InvestmentsPage({ searchParams: Promise.resolve({}) }),
  );
  expect(html.match(/<h1\b/g)).toHaveLength(1);
  expect(html).toMatch(/<h1[^>]*>Investments<\/h1>/);
  expect(html).toContain("Loading investments");
  expect(html).not.toMatch(/local|\$\d/i);
});

it("distinguishes no investment accounts from missing holdings", async () => {
  vi.stubGlobal("fetch", async () => Response.json([checking]));
  expect(await page()).toContain("No investment accounts");
});

it("keeps a dated account value when holdings have never been reported", async () => {
  vi.stubGlobal("fetch", async (request: Request) =>
    Response.json(request.url.endsWith("/accounts") ? [fund] : report),
  );
  const text = await page();
  expect(text).toContain(
    "Alder Invest reported a balance without a list of holdings.",
  );
  expect(text).toContain("$500.00");
  expect(text).toContain("Jan 1, 2026");
  expect(text).not.toMatch(/has a price|holds nothing|0\.0%/);
});

it("recognizes an empty snapshot with reported zero cash", async () => {
  vi.stubGlobal("fetch", async (request: Request) =>
    Response.json(
      request.url.endsWith("/accounts")
        ? [fund]
        : {
            ...report,
            holdings: {
              as_of: "2025-12-31T21:00:00Z",
              cash: { amount: "0.00", share: null },
              positions: [],
              valued: "0",
              coverage: "0.000000",
            },
          },
    ),
  );
  const text = await page();
  expect(text).toContain("This account holds nothing");
  expect(text).toContain("Dec 31, 2025");
});

it("offers a retry when account discovery fails", async () => {
  vi.stubGlobal("fetch", async () => {
    throw new Error("Timeout");
  });
  expect(await page()).toContain("Investments could not be loaded. Try again");
});

const oak = {
  security_id: "d",
  name: "Oak",
  symbol: null,
  quantity: "3",
  price: { amount: "100", currency: "USD" },
  value: { amount: "300", currency: "USD" },
  status: "valued",
  share: "1.000000",
};
const maple = { ...fund, id: MAPLE, name: "Maple", balance: null };
const gone = { ...fund, id: "gone", name: "Gone", archived_at: "2026-01-01" };
const as_of = "2025-12-31T21:00:00Z";
const together = {
  currency: "USD",
  value: "500",
  accounts: [
    {
      account_id: fund.id,
      name: "Birch",
      institution_name: "Alder Invest",
      currency: "USD",
      account_value: report.account_value,
      holdings_as_of: as_of,
      status: "counted",
    },
    {
      account_id: MAPLE,
      name: "Maple",
      institution_name: null,
      currency: "USD",
      account_value: null,
      holdings_as_of: null,
      status: "no_value",
    },
  ],
  positions: [
    {
      ...oak,
      parts: [
        {
          account_id: fund.id,
          as_of,
          quantity: "3",
          price: oak.price,
          value: oak.value,
        },
      ],
    },
  ],
  cash: null,
  cash_unavailable: [fund.id],
  valued: "300",
  coverage: null,
};

it("reads the active demo accounts together", async () => {
  const timeout = vi.spyOn(AbortSignal, "timeout");
  const fetch = vi.fn(async (request: Request) =>
    Response.json(
      request.url.endsWith("/portfolio")
        ? together
        : [checking, fund, maple, gone],
    ),
  );
  vi.stubGlobal("fetch", fetch);
  const text = await page();
  expect(text).toContain("All investments Birch Maple");
  expect(text).toContain("Portfolio value $500.00");
  expect(text).toContain("1 of 2 accounts · Reported balances · Jan 1, 2026");
  expect(text).toContain(
    "Maple has no reported value, so the total leaves it out",
  );
  expect(text).toContain("Maple has no list of holdings.");
  expect(text).toContain("Birch did not report its cash.");
  expect(text).toContain("Oak Birch");
  expect(text).toMatch(/Birch \$500\.00 .*Maple Unavailable/);
  expect(text).not.toMatch(/\breturns?\b|\bgain\b|Gone/);
  expect(timeout.mock.calls).toEqual([[10000], [10000]]);
  expect(
    fetch.mock.calls.map(([request]) => {
      expect(request.method).toBe("GET");
      expect(request.cache).toBe("no-store");
      expect(request.headers.has("authorization")).toBe(false);
      return new URL(request.url).pathname;
    }),
  ).toEqual(["/v1/demo/accounts", "/v1/demo/portfolio"]);
});

// An API from before RKI-254 answers 404.
it.each([404, 503])(
  "keeps the accounts when all of them together answer %d",
  async (status) => {
    vi.stubGlobal("fetch", async (request: Request) =>
      request.url.endsWith("/portfolio")
        ? new Response(null, { status })
        : Response.json([fund, { ...maple, balance: { amount: "70" } }]),
    );
    const text = await page();
    expect(text).toContain("All investments could not be loaded. Try again");
    expect(text).toMatch(/Birch \$500\.00 .*Maple \$70\.00/);
  },
);

it("opens the account in the address, and all for one that is not there", async () => {
  const fetch = vi.fn(async (request: Request) =>
    Response.json(
      request.url.endsWith("/accounts")
        ? [fund, maple, gone]
        : request.url.endsWith("/portfolio")
          ? together
          : {
              ...report,
              holdings: { as_of, cash: null, positions: [oak] },
            },
    ),
  );
  vi.stubGlobal("fetch", fetch);
  const text = await page(fund.id);
  expect(text).toContain("Birch value $500.00");
  expect(text).toContain("$300.00 of the $500.00 that was reported");
  expect(text).not.toContain("Portfolio value");
  for (const id of ["gone", "../overview", "x"])
    expect(await page(id)).toContain("Portfolio value");
});

it.each([
  ["2025-12-24T01:30:00Z", "Dec 23, 2025"],
  ["2025-07-01T04:30:00Z", "Jul 1, 2025"],
])("dates holdings of %s by the day in New York", async (as_of, day) => {
  const holdings = { as_of, cash: null, positions: [] };
  vi.stubGlobal("fetch", async (request: Request) =>
    Response.json(
      request.url.endsWith("/accounts") ? [fund] : { ...report, holdings },
    ),
  );
  expect(await page()).toContain(`As of ${day}`);
});

const row = (change: object) => ({
  ...{ id: "a", name: "Brokerage", institution_name: "Alder Invest" },
  ...{ source: "bank", currency: "USD", balance: null, ...change },
});

it("names no one else for a value that the owner typed in", () => {
  const [typed, sent] = listed([row({ source: "manual" }), row({ name: "B" })]);
  expect([typed.institution, sent.institution]).toEqual([null, "Alder Invest"]);
});

it.each([
  [
    [{}, { name: "Birch" }],
    ["Brokerage", "Birch"],
  ],
  [
    [{}, { institution_name: "Cedar" }, { source: "manual" }],
    ["Alder Invest", "Cedar", "typed in"],
  ],
  [
    [{ mask: "1111" }, { mask: "2222" }, { institution_name: "Cedar" }],
    ["ends in 1111", "ends in 2222", "Cedar"],
  ],
  [
    [{ mask: "1111" }, { mask: "1111" }],
    ["1 of 2", "2 of 2"],
  ],
])("tells accounts with the same name apart", (changes, expected) => {
  const names = listed(changes.map(row)).map(({ name }) => name);
  expect(names).toEqual(
    changes.length === 2 && "name" in changes[1]
      ? expected
      : expected.map((detail) => `Brokerage (${detail})`),
  );
});

it("shows the balances that the total is made of", async () => {
  const older = { ...fund, balance: { amount: "400" } };
  vi.stubGlobal("fetch", async (request: Request) =>
    Response.json(
      request.url.endsWith("/portfolio") ? together : [older, maple],
    ),
  );
  // Before the total is there, the cards show what the accounts were listed with.
  const [waiting, ready] = (await page()).split("Portfolio value $500.00");
  expect(waiting).toMatch(/Birch \$400\.00 .*Maple Unavailable/);
  expect(ready).toMatch(/Birch \$500\.00 .*Maple Unavailable/);
  expect(ready).not.toContain("$400.00");
});

it("uses those names for the parts of a holding too", async () => {
  const twin = { ...maple, name: "Birch", institution_name: "Cedar" };
  vi.stubGlobal("fetch", async (request: Request) =>
    Response.json(request.url.endsWith("/portfolio") ? together : [fund, twin]),
  );
  const text = await page();
  expect(text).toContain("Birch (Cedar) has no reported value");
  expect(text).toContain("Oak Birch (Alder Invest)");
});
