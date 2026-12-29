"use client";
import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { useCashFlow } from "../../components/cash-flow-view";
import { LookingAhead } from "../../components/overview/looking-ahead";
import {
  demoChoice,
  RecurringReport,
  RecurringTitle,
} from "../../components/overview/recurring";
import { FailedTile, LoadingTile } from "../../components/overview/tile";
import { Section, useRequest } from "../../components/report";
import { breakdown, vendors } from "../cash-flow/fixtures";
import { forecast, purchases, recurring } from "./fixtures";

function TilePreview({ name }: { name: string }) {
  const [initial] = useState(() =>
    Promise.resolve(name === "failing" ? null : forecast(name)),
  );
  const request = useRequest(initial, async () => forecast());
  const { dialog, show } = useCashFlow({
    loadBreakdown: async (interval) => breakdown("normal", interval),
    loadVendors: async (period, category) =>
      vendors("normal", period, category),
  });
  return (
    <div className="max-w-[41.75rem]">
      <Section
        {...request}
        name="Looking ahead"
        fallback={<LoadingTile name="Looking ahead" />}
        failureWrapper={FailedTile}
      >
        {(data) => (
          <LookingAhead
            {...data}
            show={show}
            loadMonth={async (month) => purchases(month)}
          />
        )}
      </Section>
      {dialog}
    </div>
  );
}
function start(name: string) {
  let list = recurring(name);
  const load = async () => list;
  const source: Parameters<typeof RecurringReport>[0]["source"] = { load };
  if (name === "fail-save" || name === "slow-save")
    source.save = async (choice) => {
      if (name === "fail-save") return null;
      await new Promise((resolve) => setTimeout(resolve, 3000));
      list = demoChoice(list, choice);
      return list;
    };
  return {
    source,
    initial: Promise.resolve(name === "fail-load" ? null : list),
  };
}
function ListPreview({ name }: { name: string }) {
  const [props] = useState(() => start(name));
  return (
    <>
      <RecurringTitle />
      <RecurringReport
        {...props}
        selected={name === "varying" ? "power" : undefined}
      />
    </>
  );
}
export function Preview() {
  const query = useSearchParams();
  const name = query.get("fixture") ?? "ready";
  const tiles = [
    "ready",
    "new",
    "none",
    "overspent",
    "moved",
    "back",
    "partial",
    "failing",
  ];
  const lists = [
    "normal",
    "long",
    "varying",
    "stopped",
    "rhythms",
    "dropped",
    "empty",
    "fail-load",
    "fail-save",
    "slow-save",
  ];
  return (
    <main className="wrap py-6 wrap-anywhere">
      {tiles.includes(name) ? (
        <TilePreview name={name} key={name} />
      ) : (
        <ListPreview name={name} key={name} />
      )}
      <nav className="mt-6 flex flex-wrap gap-4">
        {[...tiles, ...lists].map((f) => (
          <a key={f} className="underline" href={"?fixture=" + f}>
            {f}
          </a>
        ))}
      </nav>
    </main>
  );
}
