"use client";

import { useEffect, useState, type ReactNode } from "react";
import { loadOverview, loadCashFlow } from "../../overview";
import { loadAccounts } from "../../transactions";
import { Report, Retry } from "../report";
import { Balances, CashFlow } from "./overview";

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
      <Report initial={balances} name="Net worth" load={loadOverview}>
        {(report) => (
          <Balances report={report} accounts={names ?? null}>
            {children}
          </Balances>
        )}
      </Report>
      <Report initial={flow} name="Cash flow" load={loadCashFlow}>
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
      {names === undefined && <p role="status">Loading account names…</p>}
    </div>
  );
}
