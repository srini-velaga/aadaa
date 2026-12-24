"use client";

import { useMemo } from "react";
import { AllocationChart } from "../charts";
import {
  formatExactAmount,
  roundAmount,
  sharesOfTotal,
  UNAVAILABLE,
} from "../charts/charts-format";
import { formatTransactionDate } from "../transactions/transactions.format";
import type { InvestmentsData, InvestmentsProps } from "./investments.types";

export type { InvestmentsData, InvestmentsProps } from "./investments.types";

const PRICE_DIGITS = 6;

function allocation({
  currency,
  accountValue,
  positions,
  cash,
}: InvestmentsData) {
  const holdings = positions
    .filter(({ quantity }) => /[1-9]/.test(quantity))
    .map((position) => ({
      id: "security-" + position.security_id,
      name: position.name,
      quantity: position.quantity,
      // A value is quantity times price, so it can miss the reported one by less
      // than a cent.
      amount:
        position.status === "valued" && position.value
          ? roundAmount(position.value.amount, currency)
          : null,
      position,
    }));
  return {
    currency,
    accountValue,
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
  const noPositions = chart.holdings.length === 1;
  const empty = noPositions && data.cash !== null && !/[1-9]/.test(data.cash);
  return (
    <div className="space-y-6 text-ink [overflow-wrap:anywhere]">
      <section className="rounded-3xl bg-soft p-5 sm:p-6">
        <h3 className="text-sm font-semibold">Reported account value</h3>
        <p className="mt-1 font-semibold text-4xl tabular-nums">
          {money(data.accountValue) ?? UNAVAILABLE}
        </p>
        <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted">
          {data.accountAsOf && (
            <p>
              Account value as of{" "}
              <time dateTime={data.accountAsOf}>
                {formatTransactionDate(data.accountAsOf)}
              </time>
            </p>
          )}
          {data.holdingsAsOf && (
            <p>
              Positions and cash as of{" "}
              <time dateTime={data.holdingsAsOf}>
                {formatTransactionDate(data.holdingsAsOf)}
              </time>
            </p>
          )}
          <p>Currency: {data.currency}</p>
        </div>
      </section>
      {!data.holdingsAsOf ? (
        <p>Holdings are unknown. No complete snapshot has been reported.</p>
      ) : noPositions && data.cash === null ? (
        <p>No positions were reported. Cash was not reported.</p>
      ) : empty ? (
        <p>
          This account holds nothing. There are no positions and cash is{" "}
          {money(data.cash)}.
        </p>
      ) : (
        <div className="grid items-start gap-6 lg:grid-cols-2">
          <AllocationChart
            state="ready"
            data={chart}
            headingLevel="h3"
            subtitle="Shares are based on valued positions and cash."
          />
          <section className="min-w-0 rounded-3xl border border-ink/10 bg-white p-4 sm:p-6">
            <h3 className="font-semibold text-2xl tracking-tight">
              Positions and cash
            </h3>
            <ul className="divide-y divide-ink/10">
              {chart.holdings.map(({ id, name, amount, position }, index) => (
                <li key={id} className="py-5 last:pb-0">
                  <h4 className="font-semibold">{name}</h4>
                  {position?.status === "unsupported" && (
                    <p className="text-sm text-muted">
                      Unsupported currency ({position.price?.currency})
                    </p>
                  )}
                  {position?.status === "unpriced" && (
                    <p className="text-sm text-muted">
                      Unpriced. There is no price we can use.
                    </p>
                  )}
                  {!position && amount === null && (
                    <p className="text-sm text-muted">Cash was not reported.</p>
                  )}
                  <dl className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-3">
                    {position && (
                      <>
                        <Figure label="Quantity" value={position.quantity} />
                        <Figure
                          label="Price"
                          value={
                            position.price &&
                            formatExactAmount(
                              roundAmount(
                                position.price.amount,
                                position.price.currency,
                                PRICE_DIGITS,
                              ),
                              position.price.currency,
                              "en-US",
                            )
                          }
                        />
                      </>
                    )}
                    <Figure label="Value" value={money(amount)} />
                    <Figure label="Share" value={shares?.[index] ?? null} />
                  </dl>
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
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
      return <h2 className="font-semibold text-2xl">No holdings yet</h2>;
    case "ready":
      return <Holdings data={props.data} />;
  }
}
