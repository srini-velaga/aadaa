import { Suspense } from "react";
import { PageTitle } from "../../components/shell";
import { loadAccounts } from "../../transactions";
import { TransactionsClient } from "./transactions-client";

export const metadata = {
  title: "Transactions · aadaa",
  description: "Activity across your accounts.",
};

async function Transactions() {
  return <TransactionsClient accounts={await loadAccounts()} />;
}

export default function TransactionsPage() {
  return (
    <>
      <PageTitle>Transactions</PageTitle>
      <p className="mb-6 text-sm text-muted">
        Category edits are not available yet in this demo.
      </p>
      <Suspense fallback={<p role="status">Loading transactions…</p>}>
        <Transactions />
      </Suspense>
    </>
  );
}
