"use client";

import type { components } from "@finance/api-client";
import { use, useEffect, useState } from "react";
import { Section, useRequest } from "../report";
import type { TransactionPage } from "../transactions/transactions.types";
import { Accounts, Totals, type Account } from "./accounts";
import { Balances } from "./balances";
import { CashFlow } from "./cash-flow";
import type { AccountNames } from "./coverage";
import { Latest } from "./latest";
import { NetWorth, NetWorthFrame } from "./net-worth";
import { Spending } from "./spending";
import { FailedTile, LoadingTile } from "./tile";

/** Null means that something could not be loaded. */
export interface OverviewSource {
  loadOverview: () => Promise<components["schemas"]["Overview"] | null>;
  loadCashFlow: () => Promise<components["schemas"]["CashFlow"] | null>;
  loadAccounts: () => Promise<Account[] | null>;
  loadLatest: () => Promise<TransactionPage | null>;
}

/** The first answer to each request, which the page asks for before it shows. */
export interface OverviewRequests {
  balances: ReturnType<OverviewSource["loadOverview"]>;
  flow: ReturnType<OverviewSource["loadCashFlow"]>;
  accounts: ReturnType<OverviewSource["loadAccounts"]>;
  latest: ReturnType<OverviewSource["loadLatest"]>;
}

const tiles =
  "grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,8fr)_minmax(0,5fr)]";

export function PendingReports() {
  return (
    <>
      <NetWorth announce={false} />
      <div className={tiles}>
        <LoadingTile name="Spending" announce={false} />
        <LoadingTile name="Accounts" announce={false} />
        <LoadingTile name="Latest" announce={false} />
        <LoadingTile name="Cash flow" ink announce={false} />
      </div>
    </>
  );
}

/** Undefined while loading, and null when it could not be loaded. */
function useAnswer<T>(request: Promise<T>) {
  const [answer, setAnswer] = useState<T>();
  useEffect(() => {
    let current = true;
    request.then((value) => {
      if (current) setAnswer(value);
    });
    return () => {
      current = false;
    };
  }, [request]);
  return answer;
}

/**
 * Someone without an account sees only the first step. Only an empty page waits for the
 * accounts, and only the first time, so that trying them again leaves it alone.
 */
function LatestOrNothing({
  page,
  accounts,
  names,
}: {
  page: TransactionPage;
  accounts: OverviewRequests["accounts"];
  names: AccountNames;
}) {
  if (page.items.length === 0 && (names ?? use(accounts))?.length === 0)
    return null;
  return <Latest page={page} />;
}

export function Reports({
  source,
  balances,
  flow,
  accounts,
  latest,
  signedIn = false,
}: OverviewRequests & { source: OverviewSource; signedIn?: boolean }) {
  const overview = useRequest(balances, source.loadOverview);
  const cashFlow = useRequest(flow, source.loadCashFlow);
  const list = useRequest(accounts, source.loadAccounts);
  const newest = useRequest(latest, source.loadLatest);
  const names = useAnswer(list.request) ?? null;
  return (
    <>
      <Section
        {...overview}
        name="Net worth"
        fallback={<NetWorth />}
        failureWrapper={NetWorthFrame}
      >
        {(report) => (
          <Balances report={report} accounts={names} signedIn={signedIn} />
        )}
      </Section>
      <div className={tiles}>
        <Section
          {...cashFlow}
          name="Spending"
          fallback={<LoadingTile name="Spending" />}
          failureWrapper={FailedTile}
        >
          {(report) => (
            <Spending report={report} accounts={names} signedIn={signedIn} />
          )}
        </Section>
        <Section
          {...list}
          name="Accounts"
          fallback={<LoadingTile name="Accounts" />}
          failureWrapper={FailedTile}
        >
          {(items) => (
            <Accounts accounts={items}>
              <Section
                {...overview}
                name="Assets and debts"
                fallback={<p className="text-sm">Loading assets and debts…</p>}
              >
                {(report) => <Totals report={report} accounts={items} />}
              </Section>
            </Accounts>
          )}
        </Section>
        <Section
          {...newest}
          name="Latest"
          fallback={<LoadingTile name="Latest" />}
          failureWrapper={FailedTile}
        >
          {(page) => (
            <LatestOrNothing page={page} accounts={accounts} names={names} />
          )}
        </Section>
        <Section
          {...cashFlow}
          name="Cash flow"
          fallback={<LoadingTile name="Cash flow" ink />}
          failureWrapper={FailedTile}
        >
          {(report) => (
            <CashFlow report={report} accounts={names} signedIn={signedIn} />
          )}
        </Section>
      </div>
    </>
  );
}
