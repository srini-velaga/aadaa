"use client";

import { ChartPanel } from "./chart-panel";
import { buildAllocationView, buildCashFlowView } from "./charts-views";
import type { AllocationData, CashFlowData, ChartProps } from "./charts.types";

/** Drawn for ink, so put it inside `bg-ink` and `on-ink`. */
export function CashFlowChart(props: ChartProps<CashFlowData>) {
  return (
    <ChartPanel
      {...props}
      bare
      defaultTitle="Monthly cash flow"
      buildView={buildCashFlowView}
    />
  );
}

export function AllocationChart(props: ChartProps<AllocationData>) {
  return (
    <ChartPanel
      {...props}
      defaultTitle="Allocation"
      buildView={buildAllocationView}
    />
  );
}
