"use client";
import { useRef } from "react";
import { useSearchParams } from "next/navigation";
import { categories } from "../../(shell)/transactions/filters";
import { CategoryList } from "../../components/category-list";
import { useCashFlow, type Source } from "../../components/cash-flow-view";
import { Tile } from "../../components/overview/tile";
import { breakdown, own, vendors } from "./fixtures";

export function Preview() {
  const fixture = useSearchParams().get("fixture") ?? "normal";
  const failed = useRef(new Set<string>());
  async function ready(key: string) {
    if (fixture === "slow" && ["month", "transport"].includes(key))
      await new Promise((resolve) => setTimeout(resolve, 1200));
    if (fixture === "failing" && !failed.current.has(key)) {
      failed.current.add(key);
      return false;
    }
    return true;
  }
  const source: Source = {
    async loadBreakdown(interval) {
      return (await ready(interval)) ? breakdown(fixture, interval) : null;
    },
    async loadVendors(period, category) {
      return (await ready(category))
        ? vendors(fixture, period, category)
        : null;
    },
  };
  const { expand, dialog } = useCashFlow(source);
  return (
    <CategoryList value={[...categories, own]}>
      <main className="wrap py-8">
        <h1 className="text-2xl font-bold">Cash flow preview</h1>
        <nav className="flex flex-wrap gap-3 py-4">
          {[
            "normal",
            "overspent",
            "many",
            "refunds",
            "first",
            "unfinished",
            "empty",
            "slow",
            "failing",
          ].map((name) => (
            <a
              key={name}
              className="min-h-11 underline"
              href={"?fixture=" + name}
            >
              {name}
            </a>
          ))}
        </nav>
        <Tile ink name="Cash flow" action={expand}>
          Synthetic preview
        </Tile>
        {dialog}
      </main>
    </CategoryList>
  );
}
