"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Forecast } from "../../components/forecast/forecast";
import { accounts, FIXTURES, start } from "./fixtures";

const arrived = () => {};

function Scene({ name, first }: { name: string; first?: string }) {
  const [source] = useState(() => start(name));
  return (
    <Forecast
      source={source}
      accounts={accounts}
      first={first}
      onArrived={arrived}
    />
  );
}

export function Preview() {
  const query = useSearchParams();
  const name = query.get("fixture") ?? "scheduled";
  return (
    <main className="wrap py-6 wrap-anywhere">
      <Scene key={name} name={name} first={query.get("account") ?? undefined} />
      <nav className="mt-6 flex flex-wrap gap-4">
        {FIXTURES.map((f) => (
          <a key={f} className="underline" href={"?fixture=" + f}>
            {f}
          </a>
        ))}
      </nav>
    </main>
  );
}
