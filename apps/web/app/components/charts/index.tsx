"use client";

import { ChartPanel } from "./chart-panel";
import {
  buildCashFlowView,
  buildNetWorthView,
  buildRankedView,
} from "./charts-views";
import type {
  AllocationData,
  CashFlowData,
  ChartProps,
  NetWorthData,
  SpendingData,
} from "./charts.types";

const buildSpendingView = (data: SpendingData, locale: string) =>
  buildRankedView(
    { currency: data.currency, items: data.categories },
    "spending",
    locale,
  );

const buildAllocationView = (data: AllocationData, locale: string) =>
  buildRankedView(
    {
      currency: data.currency,
      items: data.holdings,
      accountValue: data.accountValue,
    },
    "allocation",
    locale,
  );

export function NetWorthChart(props: ChartProps<NetWorthData>) {
  return (
    <ChartPanel
      {...props}
      defaultTitle="Net worth"
      buildView={buildNetWorthView}
    />
  );
}

export function CashFlowChart(props: ChartProps<CashFlowData>) {
  return (
    <ChartPanel
      {...props}
      defaultTitle="Monthly cash flow"
      buildView={buildCashFlowView}
    />
  );
}

export function SpendingChart(props: ChartProps<SpendingData>) {
  return (
    <ChartPanel
      {...props}
      defaultTitle="Spending by category"
      buildView={buildSpendingView}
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
