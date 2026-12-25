"use client";

import { useState } from "react";
import {
  Investments,
  type InvestmentsProps,
} from "../../components/investments";
import { syntheticInvestments as data } from "../../components/investments/investments.fixtures";

const scenarios: Record<string, InvestmentsProps> = {
  "Partial coverage": { state: "ready", name: "Brokerage", data },
  "Still loading": { state: "loading" },
  "Nothing recorded": { state: "empty" },
  "Load failed": { state: "failed" },
  "Negative cash": {
    state: "ready",
    name: "Brokerage",
    data: { ...data, cash: "-100.00" },
  },
  "Unknown account value": {
    state: "ready",
    name: "Brokerage",
    data: { ...data, accountValue: null, accountAsOf: null },
  },
};

export function InvestmentsPreviewClient() {
  const [scenario, setScenario] = useState("Partial coverage");
  return (
    <div className="space-y-6">
      <div className="rounded-3xl border border-dashed border-muted p-4 sm:px-6">
        <label
          htmlFor="preview-scenario"
          className="block text-sm font-medium text-ink"
        >
          Preview scenario
        </label>
        <select
          id="preview-scenario"
          value={scenario}
          onChange={(event) => setScenario(event.target.value)}
          className="mt-1.5 block min-h-11 w-full max-w-sm rounded-xl border border-muted bg-white px-3.5 py-2.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          {Object.keys(scenarios).map((label) => (
            <option key={label}>{label}</option>
          ))}
        </select>
      </div>
      <Investments {...scenarios[scenario]} />
    </div>
  );
}
