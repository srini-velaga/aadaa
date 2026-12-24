import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, it, vi } from "vitest";
import Overview from "./(shell)/page";
import pkg from "../package.json";

afterEach(() => {
  vi.unstubAllGlobals();
});

it("renders a local overview without inventing balances", async () => {
  vi.stubGlobal("fetch", async () => Response.json(null));
  const html = renderToStaticMarkup(await Overview());
  expect(html).toContain("Overview");
  expect(html).toContain("No accounts yet");
  expect(html).toContain("Check API");
  expect(html).not.toMatch(/\$\d/);
});

it("requires review of new runtime dependencies to keep data behind the API", () => {
  expect(Object.keys(pkg.dependencies).sort()).toEqual([
    "@finance/api-client",
    "echarts",
    "lucide-react",
    "next",
    "react",
    "react-dom",
  ]);
});
