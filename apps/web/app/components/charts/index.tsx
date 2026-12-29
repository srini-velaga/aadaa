"use client";

import { ChartPanel } from "./chart-panel";
import { buildCashFlowView } from "./charts-views";
import type { CashFlowData, ChartProps } from "./charts.types";

/** Drawn for ink, so put it inside `ink-tile` and `on-ink`. */
export function CashFlowChart(props: ChartProps<CashFlowData>) {
  return (
    <ChartPanel
      {...props}
      defaultTitle="Monthly cash flow"
      buildView={buildCashFlowView}
    />
  );
}
