import type { components } from "@finance/api-client";
import { renderToStaticMarkup as render } from "react-dom/server";
import { expect, it } from "vitest";
import { categories } from "../../(shell)/transactions/filters";
import { merchants } from "../../preview/pace/cash";
import { CategoryList } from "../category-list";
import { TopMerchants } from "./merchants";
import { orNoMerchants } from "./merchants-answer";

type Merchants = components["schemas"]["Merchants"];
const show = (list: Merchants["merchants"]) =>
  render(
    <CategoryList value={categories}>
      <TopMerchants merchants={list} />
    </CategoryList>,
  ).replace(/<[^>]+>/g, "");

it("ranks who most of it went to, with how many payments", () => {
  expect(show(merchants("repair", "2026-12").merchants)).toBe(
    "Cedar Apartments1 payment · Housing$1,250.00" +
      "Park Auto1 payment · Other$700.00" +
      "Maple Market5 payments · Groceries$288.60" +
      "Oak Fuel3 payments · Transport$159.60" +
      "Orchard Foods2 payments · Groceries$107.60",
  );
});

it("calls them transactions when money came back or some aren't listed", () => {
  const [refunded] = merchants("normal", "2026-11").merchants;
  expect(show([refunded])).toContain("2 transactions");
  const [market] = merchants("two-days", "2026-12").merchants;
  expect(show([{ ...market, count: 51 }])).toContain("51 transactions");
  expect(show([{ ...market, categories: ["dining", "groceries"] }])).toContain(
    "1 payment · 2 categories",
  );
});

it("lists nobody with an older API, and fails with any other answer", async () => {
  const answer = (status: number) =>
    orNoMerchants(
      "2026-12",
      Promise.resolve({
        error: { detail: "No access yet" },
        response: new Response(null, { status }),
      }),
    );
  const missing = await answer(404);
  expect(missing.response.ok).toBe(true);
  expect(missing.data?.merchants).toEqual([]);
  const failed = await answer(503);
  expect(failed.response.ok).toBe(false);
  expect(failed.data).toBeUndefined();
  // The session reads why it was refused.
  expect((await answer(401)).error).toEqual({ detail: "No access yet" });
});
