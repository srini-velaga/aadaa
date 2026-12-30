"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { categories } from "../../(shell)/transactions/filters";
import { inTurn } from "../../(shell)/transactions/private";
import { CategoryList } from "../../components/category-list";
import { Alerts } from "../../components/overview/alerts";
import type { AlertList } from "../../components/overview/alert-model";
import { useRequest } from "../../components/report";
import type { OverviewSource } from "../../components/overview/reports";
import { own } from "../cash-flow/fixtures";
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
  const source: Parameters<typeof Alerts>[0]["source"] = {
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
  return { source, first, accounts, load: async () => list };
}
function Example({ name }: { name: string }) {
  const [{ source, first, accounts, load }] = useState(() => start(name));
  const request = useRequest(first, load);

  return (
    <CategoryList value={[...categories, own]}>
      <main className="wrap py-8">
        <h1 className="mb-4 text-2xl font-bold">Alerts preview</h1>
        <div className="grid max-w-[29.25rem] gap-4">
          <Alerts
            source={source}
            request={request}
            accounts={accounts}
            count={name === "all" ? 2 : 0}
          />
        </div>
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
      </main>
    </CategoryList>
  );
}
export function Preview() {
  const name = useSearchParams().get("fixture") ?? "all";
  return <Example key={name} name={name} />;
}
