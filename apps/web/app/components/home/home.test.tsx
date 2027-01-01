import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import HomePage, { generateMetadata } from "../../page";
import { Excerpts } from "./excerpts";
import excerpts from "./excerpts.json";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: () => {} }),
}));

const SIGN_IN = "https://private.example/sign-in";

beforeEach(() => {
  vi.stubEnv("SUPABASE_ISSUER", undefined);
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", undefined);
  vi.stubEnv("SIGN_IN_URL", undefined);
});

afterEach(() => {
  vi.unstubAllEnvs();
});

vi.mock("next/headers", () => ({ headers: async () => new Headers() }));

const html = async () => renderToStaticMarkup(await HomePage());
const links = async () =>
  [...(await html()).matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/g)].map(
    ([, href, label]) => [label.replace(/<[^>]*>/g, ""), href],
  );
const text = async () => (await html()).replace(/<[^>]*>/g, " ");

it("invites once to the demo and says that its data is made up", async () => {
  expect(await html()).toMatch(
    /<h1[^>]*>Your money, <br\/>in one clear view\.<\/h1>/,
  );
  expect(await text()).toContain("Sample data · No sign-in needed");
  expect(await links()).toEqual([
    ["Try the demo", "/overview"],
    ["What do I own?", "/overview"],
    ["Where did it go?", "/trends"],
    ["What was that charge?", "/transactions"],
    ["Privacy policy", "/privacy"],
    ["How it was built", expect.stringContaining("docs/case-study.md")],
    ["Code on GitHub", expect.stringContaining("https://github.com/")],
  ]);
});

it("links to the private site's sign-in only when it is set", async () => {
  expect(await text()).not.toMatch(/sign in\b/i);
  vi.stubEnv("SIGN_IN_URL", SIGN_IN);
  expect((await links()).filter(([, href]) => href === SIGN_IN)).toEqual([
    ["Sign in", SIGN_IN],
  ]);
});

it.each([
  "",
  "http://private.example/sign-in",
  "https://private.example/",
  "https://name:word@private.example/sign-in",
  "https://private.example/sign-in?next=x",
  "javascript:alert(1)//https://private.example/sign-in",
  `x\n${SIGN_IN}`,
])("leaves out a sign-in address that is not one: %j", async (address) => {
  vi.stubEnv("SIGN_IN_URL", address);
  expect(await text()).not.toMatch(/sign in\b/i);
});

it("offers accounts by invitation only", async () => {
  vi.stubEnv("SIGN_IN_URL", SIGN_IN);
  expect(await html()).toMatch(/By invitation<\/p><a [^>]*>Sign in</);
  expect(await text()).toContain("by invitation while it is being tested");
  expect(await text()).not.toMatch(/sign up|create an account|waitlist/i);
});

it("gives each question a figure, its date and what it covers", async () => {
  const page = (await text()).replace(/\s+/g, " ");
  const { overview, trends, transactions } = excerpts;
  expect(overview.coverage).toEqual({ included: 5, total: 5 });
  expect(trends.coverage).toEqual({ included: 5, total: 5 });
  expect(transactions).toHaveLength(1);
  for (const excerpt of [
    "Overview What do I own? $26,929.52 Net worth · Jan 1, 2026 5 accounts",
    "Trends Where did it go? $3,283.13 Spent · December 2025 5 accounts",
    "Transactions What was that charge? Money out -$12.80 Café · Dec 23, 2025 Dining · Posted",
  ])
    expect(page).toContain(excerpt);
  expect(page).not.toMatch(/partial|unavailable/i);
});

it("says so when the demo knows only a part", () => {
  const partial = structuredClone(excerpts);
  partial.overview.coverage.included = 4;
  partial.trends.coverage.included = 3;
  partial.trends.months[0].partial = true;
  const page = renderToStaticMarkup(<Excerpts demo="" saved={partial} />);
  expect(page).toContain("Partial: 4 of 5 accounts included");
  expect(page).toContain("Partial: 3 of 5 accounts included");
  expect(page).toContain("Spent · December 2025 (partial)");
});

it("has its own link preview", () => {
  const { title, openGraph } = generateMetadata();
  expect(title).toBe("aadaa · Your money, in one clear view");
  expect(openGraph).toMatchObject({
    title: "aadaa",
    images: [{ url: "/link-preview.png" }],
  });
});

describe("the private site", () => {
  beforeEach(() => {
    vi.stubEnv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1");
    vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic");
    // The demo's setting means nothing here.
    vi.stubEnv("SIGN_IN_URL", SIGN_IN);
  });

  it("links to its own sign-in and to the demo site", async () => {
    vi.stubEnv("DEMO_URL", "https://demo.example");
    const app = (await links()).filter(
      ([, href]) => !href.includes("github.com"),
    );
    expect(new Set(app.map(([, href]) => href))).toEqual(
      new Set([
        "/sign-in",
        "/privacy",
        "https://demo.example/overview",
        "https://demo.example/trends",
        "https://demo.example/transactions",
      ]),
    );
    expect(await text()).toContain("Sample data");
  });

  it.each([undefined, "http://demo.example", "https://demo.example/x", "/"])(
    "shows no demo without a usable address: %j",
    async (address) => {
      vi.stubEnv("DEMO_URL", address);
      expect((await links()).map(([label]) => label)).toEqual([
        "Sign in",
        "Sign in",
        "Privacy policy",
        "How it was built",
        "Code on GitHub",
      ]);
      expect(await text()).not.toMatch(/demo|sample|\$/i);
    },
  );

  it("has no link preview", () => {
    expect(generateMetadata()).toEqual({});
  });
});
