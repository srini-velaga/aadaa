import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import HomePage, { generateMetadata } from "../../page";

vi.mock("next/navigation", () => ({
  redirect: (address: string) => {
    throw new Error(`redirect ${address}`);
  },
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
  expect(text()).toMatch(/Vacation savings\s+Unknown on Jan 1, 2026/);
  expect(text().match(/Unavailable/g)).toHaveLength(2);
  expect(text()).toContain("Positions and cash as of Dec 31, 2025.");
  expect(text()).toContain(
    "Valued holdings cover 91.5% of the reported account value.",
  );
});

it("has its own link preview", () => {
  const { title, openGraph } = generateMetadata();
  expect(title).toBe("aadaa · Your money, in one clear view");
  expect(openGraph).toMatchObject({
    title: "aadaa",
    images: [{ url: "/social-ivory.png" }],
  });
});

it("stays off the private site for now", () => {
  vi.stubEnv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic");
  expect(html).toThrow("redirect /overview");
  expect(generateMetadata()).toEqual({});
});
