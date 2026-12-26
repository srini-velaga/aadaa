import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GROUND, WIDTH } from "../hills/hills";
import HomePage, { generateMetadata } from "../../page";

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

const html = () => renderToStaticMarkup(<HomePage />);
const links = () =>
  [...html().matchAll(/<a\b[^>]*href="([^"]*)"[^>]*>(.*?)<\/a>/g)].map(
    ([, href, label]) => [label, href],
  );
const text = () => html().replace(/<[^>]*>/g, " ");

it("leads to the demo and says that its data is made up", () => {
  expect(html()).toMatch(/<h1[^>]*>Your money, in one clear view<\/h1>/);
  expect(text()).toContain("Made-up data. No sign-in needed.");
  expect(links()).toEqual([
    ["Try the demo", "/overview"],
    ["Try the demo", "/overview"],
    ["Open the demo", "/overview"],
    ["Overview", "/overview"],
    ["Transactions", "/transactions"],
    ["Accounts", "/accounts"],
    ["Investments", "/investments"],
    ["Try the demo", "/overview"],
    ["Privacy policy", "/privacy"],
    ["How it was built", expect.stringContaining("docs/case-study.md")],
    ["Code on GitHub", expect.stringContaining("https://github.com/")],
  ]);
});

it("links to the private site's sign-in only when it is set", () => {
  expect(text()).not.toMatch(/sign in\b/i);
  vi.stubEnv("SIGN_IN_URL", SIGN_IN);
  expect(links().filter(([, href]) => href === SIGN_IN)).toEqual([
    ["Sign in", SIGN_IN],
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
])("leaves out a sign-in address that is not one: %j", (address) => {
  vi.stubEnv("SIGN_IN_URL", address);
  expect(text()).not.toMatch(/sign in\b/i);
});

it("offers accounts by invitation only", () => {
  vi.stubEnv("SIGN_IN_URL", SIGN_IN);
  expect(text()).toContain("Accounts are by invitation");
  expect(text()).not.toMatch(/sign up|create an account|waitlist/i);
});

it("shows what is unknown and what is partial", () => {
  expect(text()).toContain("As of Jan 1, 2026");
  expect(text()).toContain("Partial: 4 of 5 accounts included");
  expect(html()).toContain(
    'aria-label="Net worth from Jan 2025 to Jan 2026, with no data for Aug 2025"',
  );
  expect(text()).toContain("The hills start at $16K, not zero.");
  // So the picture has to end where the scale starts.
  expect(html()).toContain(`viewBox="0 0 ${WIDTH} ${GROUND}"`);
  expect(text()).toMatch(/Vacation savings\s+Unknown on Jan 1, 2026/);
  expect(text().match(/Unavailable/g)).toHaveLength(1);
  expect(text()).toContain("Positions and cash as of Dec 31, 2025.");
  expect(text()).toContain(
    "91.5% of it has a price. Private note has none, so it is not in the shares.",
  );
  expect(html()).toContain(
    'aria-label="Total market fund 66.7%, Bond fund 18.4%, and Cash 14.9%"',
  );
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

  it("links to its own sign-in and to the demo site", () => {
    vi.stubEnv("DEMO_URL", "https://demo.example");
    const app = links().filter(([, href]) => !href.includes("github.com"));
    expect(new Set(app.map(([, href]) => href))).toEqual(
      new Set([
        "/sign-in",
        "/privacy",
        "https://demo.example/overview",
        "https://demo.example/transactions",
        "https://demo.example/accounts",
        "https://demo.example/investments",
      ]),
    );
    expect(text()).toContain("Made-up data.");
  });

  it.each([undefined, "http://demo.example", "https://demo.example/x", "/"])(
    "shows no demo without a usable address: %j",
    (address) => {
      vi.stubEnv("DEMO_URL", address);
      expect(links().map(([label]) => label)).toEqual([
        "Sign in",
        "Sign in",
        "Sign in",
        "Privacy policy",
        "How it was built",
        "Code on GitHub",
      ]);
      expect(text()).not.toMatch(/demo|made-up|\$/i);
    },
  );

  it("has no link preview", () => {
    expect(generateMetadata()).toEqual({});
  });
});
