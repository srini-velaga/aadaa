import { Reports } from "../../components/overview/reports";
import { loadOverview, loadCashFlow } from "../../overview";
import { signInConfig } from "../../session/config";
import { loadAccounts } from "../../transactions";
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
      source={{ loadOverview, loadCashFlow, loadAccounts }}
      balances={loadOverview()}
      flow={loadCashFlow()}
      accounts={loadAccounts()}
    />
  );
}
