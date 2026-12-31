"use client";
import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { QuarterLabel } from "../../components/overview/alerts";
import { quarterLink, readQuarter } from "../../components/card-rewards/model";
import { GroupTile } from "../../components/accounts/accounts";
import { Rewards } from "../../components/card-rewards/rewards";
import { alert, example } from "./fixtures";

function Example({ name }: { name: string }) {
  const [{ accounts, source }] = useState(() => example(name));
  const search = useSearchParams();
  const [quarter] = useState(() => readQuarter(search));
  if (name === "alert")
    return (
      <main className="wrap py-8">
        <a
          className="flex h-16 max-w-md items-center gap-3 rounded-xl bg-white px-3"
          href={quarterLink(alert, false).slice("/overview".length)}
        >
          <QuarterLabel alert={alert} />
        </a>
      </main>
    );
  return (
    <main className="wrap py-8">
      <h1 className="mb-4 text-2xl font-bold">Card rewards</h1>
      <div className="max-w-[35.5rem] wrap-anywhere">
        <Rewards source={source} quarter={quarter}>
          <GroupTile
            group={{
              id: "debts",
              name: "Cards and loans",
              accounts,
              sum: name === "long" ? "2573.98" : "2142.18",
            }}
            leftOut={null}
          />
        </Rewards>
      </div>
      <nav className="mt-4 flex flex-wrap gap-x-4">
        {[
          "all",
          "alert",
          "long",
          "fail-load",
          "fail-products",
          "fail-save",
          "slow",
        ].map((key) => (
          <a key={key} className="py-3 underline" href={"?fixture=" + key}>
            {key}
          </a>
        ))}
      </nav>
    </main>
  );
}
export function Preview() {
  const name = useSearchParams().get("fixture") ?? "all";
  return <Example key={name} name={name} />;
}
