"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { categories } from "../../(shell)/transactions/filters";
import { inTurn } from "../../(shell)/transactions/private";
import { CategoryList } from "../../components/category-list";
import { useAlerts } from "../../components/overview/alerts";
import type { AlertList } from "../../components/overview/alert-model";
import type { OverviewSource } from "../../components/overview/reports";
import { breakdown, own, vendors } from "../cash-flow/fixtures";
import { fixture } from "./fixtures";

function start(name: string) {
  let list = fixture(name);
  const next = inTurn();
  const save = next(async (id: string | null) => {
    if (name === "slow" || name.startsWith("fail-"))
      await new Promise((resolve) => setTimeout(resolve, 700));
    if (name === "fail-save" || name === "fail-reset") return null;
    list = {
      ...list,
      alerts: list.alerts.map((a) => ({
        ...a,
        read: id !== null && (a.read || id === a.id),
      })),
    };
    return list;
  });
  const source: Parameters<typeof useAlerts>[0] = {
    loadAlerts: async () => list,
    loadBreakdown: async (interval) => breakdown("normal", interval),
    loadVendors: async (period, category) =>
      vendors("normal", period, category),
    readAlert: save,
    bringAlertsBack: () => save(null),
  };
  const accounts: ReturnType<OverviewSource["loadAccounts"]> =
    Promise.resolve(null);
  const first = new Promise<AlertList | null>((resolve) =>
    setTimeout(
      () => resolve(name === "fail-load" ? null : list),
      name === "loading" ? 3000 : 0,
    ),
  );
  return { source, first, accounts };
}
function Example({ name }: { name: string }) {
  const [{ source, first, accounts }] = useState(() => start(name));
  const { tile, dialog } = useAlerts(source, first, accounts);
  return (
    <CategoryList value={[...categories, own]}>
      <main className="wrap py-8">
        <h1 className="mb-4 text-2xl font-bold">Alerts preview</h1>
        <div className="max-w-[29.25rem]">{tile}</div>
        <nav className="mt-5 flex flex-wrap gap-4">
          {[
            "all",
            "one",
            "none",
            "read",
            "unknown",
            "long",
            "loading",
            "fail-load",
            "fail-save",
            "fail-reset",
            "slow",
          ].map((key) => (
            <a className="underline" key={key} href={"?fixture=" + key}>
              {key}
            </a>
          ))}
        </nav>
        {dialog}
      </main>
    </CategoryList>
  );
}
export function Preview() {
  const name = useSearchParams().get("fixture") ?? "all";
  return <Example key={name} name={name} />;
}
