import { Reports } from "../../components/overview/reports";
import { loadOverview, loadCashFlow } from "../../overview";
import { loadAccounts } from "../../transactions";

export const metadata = {
  title: "Overview · aadaa",
  description: "Your personal finance overview.",
};

export const dynamic = "force-dynamic";

export default function Overview() {
  return (
    <Reports
      balances={loadOverview()}
      flow={loadCashFlow()}
      accounts={loadAccounts()}
    />
  );
}
