import { ChartLine } from "lucide-react";
import { EmptyState, PageTitle } from "../../components/shell";

export const metadata = {
  title: "Investments · aadaa",
  description: "Holdings across your accounts.",
};

export default function InvestmentsPage() {
  return (
    <>
      <PageTitle>Investments</PageTitle>
      <EmptyState icon={ChartLine} title="No investments to show">
        Investments are not available yet. This page is not connected to any
        holdings, so there are no values to show.
      </EmptyState>
    </>
  );
}
