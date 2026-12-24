"use client";

import type { components } from "@finance/api-client";
import { useEffect, useState } from "react";
import { Loading, Report, Retry } from "../report";
import type { TransactionAccountOption } from "../transactions/transactions.types";
import { Balances, CashFlow, NetWorthCard, NetWorthFrame } from "./overview";

/** Null means that something could not be loaded. */
export interface OverviewSource {
  loadOverview: () => Promise<components["schemas"]["Overview"] | null>;
  loadCashFlow: () => Promise<components["schemas"]["CashFlow"] | null>;
  loadAccounts: () => Promise<TransactionAccountOption[] | null>;
}

function PendingBalances({ announce = true }: { announce?: boolean }) {
  return (
    <>
      <NetWorthCard accounts={null} announce={announce} />
      <div aria-hidden className="h-[34rem] rounded-3xl bg-soft" />
      <div aria-hidden className="h-24 rounded-3xl bg-soft" />
    </>
  );
}

function PendingFlow({ announce = true }: { announce?: boolean }) {
  return (
    <div className="min-h-screen">
      <Loading name="Cash flow" announce={announce} />
    </div>
  );
}

export function PendingReports() {
  return (
    <>
      <PendingBalances announce={false} />
      <div className="mt-2 space-y-6">
        <PendingFlow announce={false} />
        <Loading name="Account names" announce={false} />
      </div>
    </>
  );
}

export function Reports({
  source,
  balances,
  flow,
  accounts,
  signedIn = false,
}: {
  source: OverviewSource;
  balances: ReturnType<OverviewSource["loadOverview"]>;
  flow: ReturnType<OverviewSource["loadCashFlow"]>;
  accounts: ReturnType<OverviewSource["loadAccounts"]>;
  signedIn?: boolean;
}) {
  const [names, setNames] = useState<Awaited<typeof accounts>>();
  const [lookup, setLookup] = useState(accounts);
  useEffect(() => {
    let current = true;
    lookup.then((value) => {
      if (current) setNames(value);
    });
    return () => {
      current = false;
    };
  }, [lookup]);
  return (
    <>
      <Report
        initial={balances}
        name="Net worth"
        load={source.loadOverview}
        fallback={<PendingBalances />}
        failureWrapper={NetWorthFrame}
      >
        {(report) => (
          <Balances
            report={report}
            accounts={names ?? null}
            signedIn={signedIn}
          />
        )}
      </Report>
      <div className="mt-2 space-y-6">
        <Report
          initial={flow}
          name="Cash flow"
          load={source.loadCashFlow}
          fallback={<PendingFlow />}
        >
          {(report) => (
            <CashFlow
              report={report}
              accounts={names ?? null}
              signedIn={signedIn}
            />
          )}
        </Report>
        {names === null && (
          <Retry
            name="Account names"
            retry={() => {
              setNames(undefined);
              setLookup(source.loadAccounts().catch(() => null));
            }}
          />
        )}
        {names === undefined && <Loading name="Account names" />}
      </div>
    </>
  );
}
