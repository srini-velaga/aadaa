import { PageTitle } from "../../components/shell";
import { PendingReports } from "../../components/overview/reports";

export default function LoadingOverview() {
  return (
    <>
      <PageTitle>Overview</PageTitle>
      <div className="relative grid grid-cols-1 gap-4">
        <PendingReports />
      </div>
    </>
  );
}
