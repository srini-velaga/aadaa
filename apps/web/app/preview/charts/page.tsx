import { Monitor } from "lucide-react";
import { Wordmark } from "../../components/wordmark";
import { CashFlowChart } from "../../components/charts";
import {
  syntheticCashFlow,
  syntheticLongAmounts,
} from "../../components/charts/charts.fixtures";
import { hideOnVercel } from "../hide-on-vercel";
import { OnInk } from "./on-ink";
import { StateSwitcher } from "./state-switcher";

export const metadata = {
  title: "Charts preview · aadaa",
  description:
    "Standalone synthetic fixture preview for the aadaa chart components and their tables.",
};

export default function ChartsPreviewPage() {
  hideOnVercel();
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
            The cash flow chart with fictional figures. Unknown periods stay as
            gaps, and the chart has a table with the exact values.
          </p>
        </section>

        <section aria-labelledby="ready-heading" className="space-y-4">
          <h2 id="ready-heading" className="text-xl font-semibold">
            With data
          </h2>
          <OnInk>
            <CashFlowChart
              state="ready"
              data={syntheticCashFlow}
              subtitle="January to June 2026"
            />
          </OnInk>
        </section>

        <section aria-labelledby="amounts-heading" className="space-y-4">
          <h2 id="amounts-heading" className="text-xl font-semibold">
            Long amounts
          </h2>
          <OnInk>
            <CashFlowChart
              state="ready"
              title="Long amounts"
              data={syntheticLongAmounts}
            />
          </OnInk>
        </section>

        <section aria-labelledby="states-heading" className="space-y-4">
          <h2 id="states-heading" className="text-xl font-semibold">
            Loading, empty and failed
          </h2>
          <div className="grid gap-5 lg:grid-cols-3">
            <OnInk>
              <CashFlowChart state="loading" title="Cash flow, loading" />
            </OnInk>
            <OnInk>
              <CashFlowChart state="empty" title="Cash flow, empty" />
            </OnInk>
            <OnInk>
              <CashFlowChart state="failed" title="Cash flow, failed" />
            </OnInk>
          </div>
          <StateSwitcher />
        </section>
      </main>
    </>
  );
}
