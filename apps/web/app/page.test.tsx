import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import Overview from "./page";
import pkg from "../package.json";

it("renders a local overview without inventing balances", () => {
  const html = renderToStaticMarkup(<Overview />);
  expect(html).toContain("Overview");
  expect(html).toContain("No accounts yet");
  expect(html).toContain("Check API");
  expect(html).not.toMatch(/\$\d/);
});

it("requires review of new runtime dependencies to keep data behind the API", () => {
  expect(Object.keys(pkg.dependencies).sort()).toEqual([
    "@finance/api-client",
    "lucide-react",
    "next",
    "react",
    "react-dom",
  ]);
});
