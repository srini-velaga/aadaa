import type { components } from "@finance/api-client";
import { renderToReadableStream, renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import AccountsPage from "../../(shell)/accounts/page";
import { read } from "../../read";

vi.mock("../../read", () => ({ read: vi.fn() }));

type Account = components["schemas"]["DemoAccount"];
const card: Account = {
  name: "Rewards",
  id: "1",
  kind: "credit_card",
  archived_at: null,
  currency: "USD",
  institution_name: null,
  source: "synthetic",
  balance: {
    amount: "642.18",
    currency: "USD",
    as_of: "2026-01-01",
    observed_at: "2026-01-02T12:00:00Z",
    note: null,
  },
};

async function render(accounts: Account[] | null) {
  vi.mocked(read).mockResolvedValueOnce(accounts);
  const stream = await renderToReadableStream(<AccountsPage />);
  await stream.allReady;
  return (await new Response(stream).text()).replace(/<!--.*?-->/g, "");
}

it("shows loading while the accounts request is pending", () => {
  vi.mocked(read).mockReturnValueOnce(new Promise(() => {}));
  expect(renderToStaticMarkup(<AccountsPage />)).toContain("Loading accounts…");
});

it("keeps API order, archived accounts and exact amounts", async () => {
  const html = await render([
    card,
    {
      ...card,
      id: "2",
      name: "Cash",
      kind: "cash",
      archived_at: "2026-01-03T12:00:00Z",
      balance: { ...card.balance!, amount: "-9007199254740993.125" },
    },
  ]);
  expect(html).toMatch(
    /Rewards.*Credit card.*\$642.18 owed.*Jan 1, 2026.*Cash/,
  );
  expect(html).toContain("Archived");
  expect(html).toContain("-$9,007,199,254,740,993.125");
  expect(html).not.toMatch(/<button|<a /);
});

it.each([
  ["loan", "-5.20", "$5.20 credit in your favor"],
  ["credit_card", "0.00", "$0.00"],
  ["mortgage", "12", "$12.00 owed"],
  ["other_debt", "-0.00", "$0.00"],
] as const)("describes %s with %s", async (kind, amount, label) => {
  const html = await render([
    { ...card, kind, balance: { ...card.balance!, amount } },
  ]);
  expect(html).toContain(">" + label + "<");
});

it("distinguishes an unknown entry from no entry", async () => {
  const missing = await render([{ ...card, balance: null }]);
  expect(missing).toContain("Unavailable");
  expect(missing).not.toMatch(/<time|\$|owed/);
  const unknown = await render([
    { ...card, balance: { ...card.balance!, amount: null } },
  ]);
  expect(unknown).toMatch(/Unavailable.*Unknown on .*Jan 1, 2026/);
  expect(unknown).not.toMatch(/\$|owed|As of/);
});

it("separates empty and failed reads", async () => {
  expect(await render([])).toContain("No accounts");
  expect(await render(null)).toContain("Try again: Accounts");
});
