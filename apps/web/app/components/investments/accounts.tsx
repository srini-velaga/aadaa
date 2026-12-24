"use client";

import { ChartLine } from "lucide-react";
import { loadHoldings, loadInvestments } from "../../investments";
import { Report } from "../report";
import { EmptyState } from "../shell/page-parts";
import { Investments } from "./index";

export function InvestmentAccounts({
  accounts,
}: {
  accounts: ReturnType<typeof loadInvestments>;
}) {
  return (
    <Report initial={accounts} load={loadInvestments} name="Investments">
      {(items) =>
        items.length === 0 ? (
          <EmptyState icon={ChartLine} title="No investment accounts">
            Positions and cash will appear here when you have an investment
            account.
          </EmptyState>
        ) : (
          <div className="space-y-10 wrap-anywhere">
            {items.map(({ id, name, holdings }) => (
              <section key={id} aria-label={name} className="space-y-4">
                <h2 className="font-semibold text-3xl tracking-tight">
                  {name}
                </h2>
                <Report
                  initial={holdings}
                  load={() => loadHoldings(id)}
                  name={`Holdings for ${name}`}
                >
                  {(report) => (
                    <Investments
                      state="ready"
                      data={{
                        currency: report.currency,
                        accountValue: report.account_value?.amount ?? null,
                        accountAsOf: report.account_value?.as_of ?? null,
                        holdingsAsOf:
                          report.holdings?.as_of.slice(0, 10) ?? null,
                        positions: report.holdings?.positions ?? [],
                        cash: report.holdings?.cash?.amount ?? null,
                      }}
                    />
                  )}
                </Report>
              </section>
            ))}
          </div>
        )
      }
    </Report>
  );
}
