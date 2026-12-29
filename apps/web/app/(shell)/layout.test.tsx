import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import ShellLayout, { generateMetadata } from "./layout";

vi.mock("next/navigation", () => ({
  usePathname: () => "/overview",
  useRouter: () => ({}),
}));

afterEach(() => {
  vi.unstubAllEnvs();
});

const introduction = "This demo uses made-up data.";
const page = () => renderToStaticMarkup(<ShellLayout>Page</ShellLayout>);

it("introduces the demo on the page and in a shared link", () => {
  vi.stubEnv("SUPABASE_ISSUER", undefined);
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", undefined);
  expect(page()).toContain(introduction);
  expect(page()).toMatch(
    /<button[^>]*popover[Tt]arget="demo-details".*Demo.*popover="auto".*made-up data.*How it was built/,
  );
  expect(page().split("<main")[1]).not.toContain(introduction);
  expect(page()).toMatch(
    /<a href="https:\/\/github\.com\/srini-velaga\/aadaa\/[^"]+"[^>]*>How it was built<\/a>/,
  );

  const { openGraph, twitter } = generateMetadata();
  expect(openGraph?.title).toBe("aadaa demo");
  expect(openGraph?.description).toContain(introduction);
  expect(twitter).toEqual({ card: "summary_large_image" });
});

it("shares an image of the size it declares", () => {
  const [image] = [generateMetadata().openGraph?.images].flat() as {
    url: string;
    width: number;
    height: number;
  }[];
  const png = readFileSync(`public${image.url}`);
  expect(png.toString("latin1", 1, 4)).toBe("PNG");
  expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([
    image.width,
    image.height,
  ]);
});

it("never presents an environment with sign-in as the demo", () => {
  vi.stubEnv("SUPABASE_ISSUER", "https://synthetic.supabase.co/auth/v1");
  vi.stubEnv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic");
  expect(page()).not.toMatch(/demo|made-up|how it was built/i);
  expect(page()).not.toContain('href="/"');
  expect(generateMetadata()).toEqual({});
});
