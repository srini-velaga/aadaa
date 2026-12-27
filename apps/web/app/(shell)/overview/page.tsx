import { loadAccounts } from "../../accounts";
import { Reports } from "../../components/overview/reports";
import {
  loadOverview,
  loadAlerts,
  loadCashFlow,
  loadBreakdown,
  loadVendors,
} from "../../overview";
import { signInConfig } from "../../session/config";
import { loadLatest } from "../../transactions";
import { PrivateOverview } from "./private-overview";

export const metadata = {
  title: "Overview · aadaa",
  description: "Your personal finance overview.",
};

export const dynamic = "force-dynamic";

export default function Overview() {
  const config = signInConfig();
  if (config) return <PrivateOverview config={config} />;
  return (
    <Reports
      source={{
        loadOverview,
        loadAlerts,
        loadCashFlow,
        loadAccounts,
        loadLatest,
        loadBreakdown,
        loadVendors,
      }}
      alerts={loadAlerts()}
      balances={loadOverview()}
      flow={loadCashFlow()}
      accounts={loadAccounts()}
      latest={loadLatest()}
    />
  );
}
