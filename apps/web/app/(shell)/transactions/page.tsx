import { ArrowLeftRight } from "lucide-react";
import { EmptyState, PageTitle } from "../../components/shell";

export const metadata = {
  title: "Transactions · Folio",
  description: "Activity across your accounts.",
};

export default function TransactionsPage() {
  return (
    <>
      <PageTitle>Transactions</PageTitle>
      <EmptyState icon={ArrowLeftRight} title="No transactions to show">
        Transactions are not available yet. This page is not connected to any
        accounts, so there is no activity to show.
      </EmptyState>
    </>
  );
}
