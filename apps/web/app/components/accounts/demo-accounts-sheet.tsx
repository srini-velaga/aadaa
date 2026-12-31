"use client";

import { Suspense, use } from "react";
import { DemoRewards } from "../card-rewards/rewards";
import type { OverviewRequests } from "../overview/reports";
import { Section, type useRequest } from "../report";
import { Sheet } from "../sheet";
import { Groups } from "./accounts";
import { useAccountsSheet } from "./sheet-state";

type Accounts = NonNullable<Awaited<OverviewRequests["accounts"]>>;

function KnownGroups({
  accounts,
  request,
}: {
  accounts: Accounts;
  request: OverviewRequests["balances"];
}) {
  return <Groups accounts={accounts} report={use(request)} />;
}

/** The accounts of the demo with their dates and card rewards. Nothing can change. */
export function DemoAccountsSheet({
  accounts,
  report,
}: {
  accounts: ReturnType<typeof useRequest<Accounts>>;
  report: OverviewRequests["balances"];
}) {
  const sheet = useAccountsSheet()!;
  return (
    <Sheet open={sheet.open} title="Accounts" onClose={sheet.close}>
      {sheet.visited && (
        <DemoRewards quarter={sheet.target?.quarter}>
          <Section {...accounts} name="Accounts">
            {(items) => (
              <Suspense fallback={<Groups accounts={items} report={null} />}>
                <KnownGroups accounts={items} request={report} />
              </Suspense>
            )}
          </Section>
        </DemoRewards>
      )}
    </Sheet>
  );
}
