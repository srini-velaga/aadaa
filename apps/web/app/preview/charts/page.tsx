import { Monitor } from "lucide-react";
import { Wordmark } from "../../components/wordmark";
import {
  AllocationChart,
  CashFlowChart,
  NetWorthChart,
  SpendingChart,
} from "../../components/charts";
import {
  syntheticAllocation,
  syntheticCashFlow,
  syntheticLongAmounts,
  syntheticLongNames,
  syntheticNetWorth,
  syntheticSpending,
} from "../../components/charts/charts.fixtures";
import { StateSwitcher } from "./state-switcher";

export const metadata = {
  title: "Charts preview · aadaa",
  description:
    "Standalone synthetic fixture preview for the aadaa chart components and their tables.",
};

export default function ChartsPreviewPage() {
  return (
    <>
      <header className="border-b border-ink/10">
        <div className="wrap flex items-center justify-between gap-4 py-5">
          <div className="flex min-w-0 items-center">
            <Wordmark />
          </div>
          <span className="flex shrink-0 items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm text-ink">
            <Monitor size={15} aria-hidden="true" />
            Synthetic preview
          </span>
        </div>
      </header>

      <main className="wrap space-y-10 py-9 sm:py-12">
        <section className="max-w-2xl">
          <h1 className="font-semibold text-3xl tracking-tight text-ink sm:text-5xl">
            Charts
          </h1>
          <p className="mt-3 text-sm leading-6 text-muted sm:text-base">
            Chart components with fictional figures. Unknown periods stay as
            gaps, and every chart has a table with the exact values.
          </p>
        </section>

        <section aria-labelledby="ready-heading" className="space-y-4">
          <h2 id="ready-heading" className="text-xl font-semibold">
            With data
          </h2>
          <div className="grid gap-5 lg:grid-cols-2">
            <NetWorthChart
              state="ready"
              data={syntheticNetWorth}
              subtitle="January to December 2026"
            />
            <CashFlowChart
              state="ready"
              data={syntheticCashFlow}
              subtitle="January to June 2026"
            />
            <SpendingChart
              state="ready"
              data={syntheticSpending}
              subtitle="December 2026"
            />
            <AllocationChart state="ready" data={syntheticAllocation} />
          </div>
        </section>

        <section aria-labelledby="names-heading" className="space-y-4">
          <h2 id="names-heading" className="text-xl font-semibold">
            Long names and amounts
          </h2>
          <SpendingChart
            state="ready"
            title="Long category names"
            data={syntheticLongNames}
          />
          <SpendingChart
            state="ready"
            title="Long amounts"
            data={syntheticLongAmounts}
          />
        </section>

        <section aria-labelledby="states-heading" className="space-y-4">
          <h2 id="states-heading" className="text-xl font-semibold">
            Loading, empty and failed
          </h2>
          <div className="grid gap-5 lg:grid-cols-3">
            <NetWorthChart state="loading" title="Net worth, loading" />
            <SpendingChart state="empty" title="Spending, empty" />
            <CashFlowChart state="failed" title="Cash flow, failed" />
          </div>
          <StateSwitcher />
        </section>
      </main>
    </>
  );
}
