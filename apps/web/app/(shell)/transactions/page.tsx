import { Suspense } from "react";
import { Loading } from "../../components/report";
import { PageTitle } from "../../components/shell";
import { signInConfig } from "../../session/config";
import { loadAccounts } from "../../transactions";
import { PrivateTransactions } from "./private-transactions";
import { TransactionsClient } from "./transactions-client";

export const metadata = {
  title: "Transactions · aadaa",
  description: "Activity across your accounts.",
};

async function Transactions() {
  return <TransactionsClient accounts={await loadAccounts()} />;
}

export default function TransactionsPage() {
  const config = signInConfig();
  if (config)
    return (
      <>
        <PageTitle>Transactions</PageTitle>
        <PrivateTransactions config={config} />
      </>
    );
  return (
    <>
      <PageTitle>Transactions</PageTitle>
      <p className="mb-6 text-sm text-muted">
        Category edits are not available yet in this demo.
      </p>
      <Suspense fallback={<Loading name="Transactions" />}>
        <Transactions />
      </Suspense>
    </>
  );
}
