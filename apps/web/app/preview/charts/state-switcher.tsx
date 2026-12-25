"use client";

import { useState } from "react";
import { CashFlowChart } from "../../components/charts";
import { syntheticCashFlow } from "../../components/charts/charts.fixtures";
import { OnInk } from "./on-ink";

const STATES = ["ready", "loading", "empty", "failed"] as const;

/** Moves one mounted chart between states, as a live page would. */
export function StateSwitcher() {
  const [state, setState] = useState<(typeof STATES)[number]>("failed");
  const title = "Switchable cash flow";
  return (
    <div className="space-y-4">
      <fieldset className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
        <legend className="mb-2 font-semibold">Chart state</legend>
        {STATES.map((option) => (
          <label key={option} className="flex min-h-11 items-center gap-2">
            <input
              type="radio"
              name="chart-state"
              checked={state === option}
              onChange={() => setState(option)}
            />
            {option}
          </label>
        ))}
      </fieldset>
      <OnInk>
        {state === "ready" ? (
          <CashFlowChart state="ready" title={title} data={syntheticCashFlow} />
        ) : state === "failed" ? (
          <CashFlowChart
            state="failed"
            title={title}
            onRetry={() => setState("loading")}
          />
        ) : (
          <CashFlowChart state={state} title={title} />
        )}
      </OnInk>
    </div>
  );
}
