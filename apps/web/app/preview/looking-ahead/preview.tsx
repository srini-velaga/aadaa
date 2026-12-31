"use client";
import { useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  demoChoice,
  RecurringReport,
  RecurringTitle,
} from "../../components/overview/recurring";
import { recurring } from "./fixtures";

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
  const name = query.get("fixture") ?? "normal";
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
      <ListPreview name={name} key={name} />
      <nav className="mt-6 flex flex-wrap gap-4">
        {lists.map((f) => (
          <a key={f} className="underline" href={"?fixture=" + f}>
            {f}
          </a>
        ))}
      </nav>
    </main>
  );
}
