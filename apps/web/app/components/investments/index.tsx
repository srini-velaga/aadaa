"use client";

import { useMemo } from "react";
import { AllocationChart } from "../charts";
import {
  formatExactAmount,
  sharesOfTotal,
  UNAVAILABLE,
} from "../charts/charts-format";
import type { InvestmentsData, InvestmentsProps } from "./investments.types";

export type { InvestmentsData, InvestmentsProps } from "./investments.types";

function allocation({
  currency,
  accountValue,
  coverage,
  positions,
  cash,
}: InvestmentsData) {
  const holdings = positions
    .filter(({ quantity }) => /[1-9]/.test(quantity))
    .map((position) => ({
      id: "security-" + position.id,
      name: position.name,
      quantity: position.quantity,
      amount:
        position.currency === currency && position.price !== null
          ? position.value
          : null,
      position,
    }));
  return {
    currency,
    accountValue,
    coverage,
    holdings: [
      ...holdings,
      { id: "cash", name: "Cash", amount: cash, position: null },
    ],
  };
}

function Figure({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <dt className="text-muted">{label}</dt>
      <dd className="mt-1 font-medium tabular-nums">{value ?? UNAVAILABLE}</dd>
    </div>
  );
}

function Holdings({ data }: { data: InvestmentsData }) {
  const chart = useMemo(() => allocation(data), [data]);
  const shares = sharesOfTotal(
    chart.holdings.map((row) => row.amount),
    "en-US",
  );
  function money(amount: string | null) {
    return formatExactAmount(amount, data.currency, "en-US");
  }
  return (
    <div className="space-y-6 text-ink [overflow-wrap:anywhere]">
      <section className="rounded-3xl bg-soft p-5 sm:p-6">
        <h2 className="text-sm font-medium">Reported account value</h2>
        <p className="mt-1 font-serif text-4xl tabular-nums">
          {money(data.accountValue) ?? UNAVAILABLE}
        </p>
        <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted">
          {data.accountAsOf && (
            <p>
              Account value as of <time>{data.accountAsOf}</time>
            </p>
          )}
          <p>
            Positions and cash as of <time>{data.holdingsAsOf}</time>
          </p>
          <p>Currency: {data.currency}</p>
        </div>
      </section>
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <AllocationChart
          state="ready"
          data={chart}
          headingLevel="h2"
          subtitle="Shares are based on valued positions and cash."
        />
        <section className="min-w-0 rounded-3xl border border-ink/10 bg-white p-4 sm:p-6">
          <h2 className="font-serif text-2xl tracking-tight">
            Positions and cash
          </h2>
          <ul className="divide-y divide-ink/10">
            {chart.holdings.map(({ id, name, amount, position }, index) => (
              <li key={id} className="py-5 last:pb-0">
                <h3 className="font-semibold">{name}</h3>
                {position && position.currency !== data.currency && (
                  <p className="text-sm text-muted">
                    Unsupported currency ({position.currency})
                  </p>
                )}
                <dl className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
                  {position && (
                    <>
                      <Figure label="Quantity" value={position.quantity} />
                      <Figure
                        label="Price"
                        value={formatExactAmount(
                          position.price,
                          position.currency,
                          "en-US",
                        )}
                      />
                    </>
                  )}
                  <Figure label="Value" value={money(amount)} />
                  <Figure label="Share" value={shares?.[index] ?? null} />
                  {position && position.price !== null && (
                    <Figure label="Price as of" value={position.priceAsOf} />
                  )}
                </dl>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}

export function Investments(props: InvestmentsProps) {
  switch (props.state) {
    case "loading":
      return <p role="status">Loading investments…</p>;
    case "failed":
      return <p role="alert">Investments could not be loaded.</p>;
    case "empty":
      return <h2 className="font-serif text-2xl">No holdings yet</h2>;
    case "ready":
      return <Holdings data={props.data} />;
  }
}
