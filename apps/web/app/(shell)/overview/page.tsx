import { Reports } from "../../components/overview/reports";
import { loadOverview } from "../../overview";
import { fitHistory } from "../../components/overview/history-range";
import { loadRecent } from "../../transactions";
import { keptIsKnown } from "../../components/overview/kept";
import { demoReports } from "./demo";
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
  const demo = config ? null : demoReports();
  return (
    <>
      <PageTitle>Overview</PageTitle>
      <div className="relative grid grid-cols-1 gap-4">
        {config && <PrivateOverview config={config} />}
        {demo && (
          <Reports
            {...demo}
            kept={demo.flow.then((report) => keptIsKnown(report, demo.source))}
            balances={fitHistory(loadOverview(), loadOverview)}
            recent={loadRecent()}
          />
        )}
      </div>
    </>
  );
}
