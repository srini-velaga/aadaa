import { loadAccounts } from "../../accounts";
import { Reports } from "../../components/overview/reports";
import {
  loadAhead,
  loadOverview,
  loadAlerts,
  loadCashFlow,
  loadBreakdown,
  loadVendors,
} from "../../overview";
import { signInConfig } from "../../session/config";
import { PageTitle } from "../../components/shell";
import { PrivateOverview } from "./private-overview";

export const metadata = {
  title: "Overview · aadaa",
  description: "Your personal finance overview.",
};

export const dynamic = "force-dynamic";

export default function Overview() {
  const config = signInConfig();
  return (
    <>
      <PageTitle>Overview</PageTitle>
      <div className="relative grid grid-cols-1 gap-4">
        {config ? (
          <PrivateOverview config={config} />
        ) : (
          <Reports
            source={{
              loadAhead,
              loadOverview,
              loadAlerts,
              loadCashFlow,
              loadAccounts,
              loadBreakdown,
              loadVendors,
            }}
            alerts={loadAlerts()}
            balances={loadOverview()}
            flow={loadCashFlow()}
            accounts={loadAccounts()}
            ahead={loadAhead()}
          />
        )}
      </div>
    </>
  );
}
