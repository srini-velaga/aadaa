import { Suspense } from "react";
import { PendingTransactions } from "../../../components/transactions/transaction-results";
import { PageTitle } from "../../../components/shell";
import { loadCashFlow, loadRecurring } from "../../../overview";
import { signInConfig } from "../../../session/config";
import { loadAccounts } from "../../../transactions";
import { PrivateTransactions } from "../private-transactions";
import { TransactionsClient } from "../transactions-client";

export const metadata = {
  title: "Transactions · aadaa",
  description: "Activity across your accounts.",
};

export const dynamic = "force-dynamic";

export default function TransactionsPage() {
  const config = signInConfig();
  if (config)
    return (
      <>
        <PageTitle withButton>Transactions</PageTitle>
        <div className="relative">
          <PrivateTransactions config={config} />
        </div>
      </>
    );
  const accounts = loadAccounts();
  return (
    <>
      <PageTitle withButton>Transactions</PageTitle>
      <div className="relative">
        <Suspense fallback={<PendingTransactions />}>
          <TransactionsClient
            accounts={accounts}
            recurring={loadRecurring()}
            flow={loadCashFlow()}
          />
        </Suspense>
      </div>
    </>
  );
}
