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

const open = () => InvestmentsPage({ searchParams: Promise.resolve({}) });

async function page() {
  const stream = await renderToReadableStream(await open());
  await stream.allReady;
  return (await new Response(stream).text())
    .replace(/<span class="text-\[0\.5em\]">/g, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/\s+/g, " ");
}

it("shows loading while waiting for investment accounts", async () => {
  vi.stubGlobal("fetch", async () => Response.json([]));
  const html = renderToStaticMarkup(await open());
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
  expect(text).toContain("Holdings are unknown");
  expect(text).toContain("$500.00");
  expect(text).toContain("Jan 1, 2026");
  expect(text).not.toMatch(/How much has a price|holds nothing/);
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

it("reads only demo investments and isolates a failed account", async () => {
  const timeout = vi.spyOn(AbortSignal, "timeout");
  const fetch = vi.fn(async (request: Request) => {
    if (request.url.endsWith("/accounts"))
      return Response.json([
        checking,
        fund,
        { ...fund, id: MAPLE, name: "Maple" },
      ]);
    if (request.url.endsWith(`/${MAPLE}/holdings`))
      return new Response(null, { status: 503 });
    return Response.json({
      ...report,
      holdings: {
        as_of: "2025-12-31T21:00:00Z",
        cash: null,
        valued: "300",
        coverage: "0.600000",
        positions: [
          {
            security_id: "d",
            name: "Oak",
            symbol: null,
            quantity: "3",
            price: { amount: "100", currency: "USD" },
            value: { amount: "300", currency: "USD" },
            status: "valued",
            share: "1.000000",
          },
        ],
      },
    });
  });
  vi.stubGlobal("fetch", fetch);
  const text = await page();
  expect(text).toContain("Birch");
  expect(text).toContain("Holdings for Maple could not be loaded. Try again");
  expect(text).toContain("How much has a price 60.0%");
  expect(text).toContain("$300.00 of the $500.00 that was reported");
  expect(text).toContain("Oak 3 at $100.00 3 $100.00 $300.00 100.0% 100.0%");
  expect(text).toContain("Cash was not reported");
  expect(text).not.toMatch(/Price as of|return|performance|\bgain\b|local/i);
  expect(timeout.mock.calls).toEqual([[10000], [10000], [10000]]);
  expect(
    fetch.mock.calls.map(([request]) => {
      expect(request.method).toBe("GET");
      expect(request.cache).toBe("no-store");
      expect(request.headers.has("authorization")).toBe(false);
      return new URL(request.url).pathname;
    }),
  ).toEqual([
    "/v1/demo/accounts",
    `/v1/demo/accounts/${fund.id}/holdings`,
    `/v1/demo/accounts/${MAPLE}/holdings`,
  ]);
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
  expect(await page()).toContain(`Positions and cash as of ${day}`);
});
