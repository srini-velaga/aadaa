import { PendingReports } from "../../components/overview/reports";
import { Landscape, OverviewFrame } from "./frame";

export default function LoadingOverview() {
  return (
    <OverviewFrame>
      <PendingReports>
        <Landscape />
      </PendingReports>
    </OverviewFrame>
  );
}
