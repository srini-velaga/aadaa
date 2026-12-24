import { Reports } from "../../components/overview/reports";
import { loadOverview, loadCashFlow } from "../../overview";
import { loadAccounts } from "../../transactions";
import { Landscape, OverviewFrame } from "./frame";

export const metadata = {
  title: "Overview · aadaa",
  description: "Your personal finance overview.",
};

export const dynamic = "force-dynamic";

export default function Overview() {
  return (
    <OverviewFrame>
      <Reports
        balances={loadOverview()}
        flow={loadCashFlow()}
        accounts={loadAccounts()}
      >
        <Landscape />
      </Reports>
    </OverviewFrame>
  );
}
