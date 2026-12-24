import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import Overview from "./(shell)/page";
import pkg from "../package.json";

afterEach(() => {
  vi.unstubAllGlobals();
});

it("shows both loading states without inventing balances", () => {
  vi.stubGlobal("fetch", async () => Response.json(null));
  const html = renderToStaticMarkup(<Overview />);
  expect(html).toContain("Overview");
  expect(html).toContain("Check API");
  expect(html).toContain("Loading net worth");
  expect(html).toContain("Loading cash flow");
  expect(html).not.toMatch(/local/i);
  expect(html).not.toMatch(/\$\d/);
});

it("requires review of new runtime dependencies to keep data behind the API", () => {
  expect(Object.keys(pkg.dependencies).sort()).toEqual([
    "@finance/api-client",
    // Sign-in only. The wider supabase-js package could also query the database.
    "@supabase/auth-js",
    "echarts",
    "lucide-react",
    "next",
    "react",
    "react-dom",
  ]);
});
