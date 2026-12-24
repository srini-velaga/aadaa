"use client";

import { useEffect, useState, type ReactNode } from "react";
import { loadOverview, loadCashFlow } from "../../overview";
import { loadAccounts } from "../../transactions";
import { Loading, Report, Retry } from "../report";
import { Balances, CashFlow, NetWorthCard, NetWorthFrame } from "./overview";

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

function BalanceScene({
  landscape,
  children,
}: {
  landscape: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="balance-report">
      <div className="absolute inset-0 row-start-1 row-end-2 -z-10 overflow-hidden rounded-3xl bg-soft">
        {landscape}
      </div>
      {children}
    </div>
  );
}

export function PendingReports({ children }: { children: ReactNode }) {
  return (
    <div className="space-y-6 wrap-anywhere">
      <BalanceScene landscape={children}>
        <PendingBalances announce={false} />
      </BalanceScene>
      <PendingFlow announce={false} />
      <Loading name="Account names" announce={false} />
    </div>
  );
}

export function Reports({
  balances,
  flow,
  accounts,
  children,
}: {
  balances: ReturnType<typeof loadOverview>;
  flow: ReturnType<typeof loadCashFlow>;
  accounts: ReturnType<typeof loadAccounts>;
  children: ReactNode;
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
    <div className="space-y-6 wrap-anywhere">
      <BalanceScene landscape={children}>
        <Report
          initial={balances}
          name="Net worth"
          load={loadOverview}
          fallback={<PendingBalances />}
          failureWrapper={NetWorthFrame}
        >
          {(report) => <Balances report={report} accounts={names ?? null} />}
        </Report>
      </BalanceScene>
      <Report
        initial={flow}
        name="Cash flow"
        load={loadCashFlow}
        fallback={<PendingFlow />}
      >
        {(report) => <CashFlow report={report} accounts={names ?? null} />}
      </Report>
      {names === null && (
        <Retry
          name="Account names"
          retry={() => {
            setNames(undefined);
            setLookup(loadAccounts().catch(() => null));
          }}
        />
      )}
      {names === undefined && <Loading name="Account names" />}
    </div>
  );
}
