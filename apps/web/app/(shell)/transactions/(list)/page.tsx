import { Suspense } from "react";
import { Loading } from "../../../components/report";
import { PageTitle } from "../../../components/shell";
import { loadSpending } from "../../../components/spending/source";
import { loadCashFlow, loadMonth, loadRecurring } from "../../../overview";
import { signInConfig } from "../../../session/config";
import { loadAccounts } from "../../../transactions";
import { PrivateTransactions } from "../private-transactions";
import { DemoSpending, TransactionsClient } from "../transactions-client";

export const metadata = {
  title: "Transactions · aadaa",
  description: "Activity across your accounts.",
};

type Accounts = ReturnType<typeof loadAccounts>;

async function Transactions({ accounts }: { accounts: Accounts }) {
  return (
    <TransactionsClient accounts={await accounts} recurring={loadRecurring()} />
  );
}

export const dynamic = "force-dynamic";

export default function TransactionsPage() {
  const config = signInConfig();
  if (config)
    return (
      <>
        <PageTitle>Transactions</PageTitle>
        <PrivateTransactions config={config} />
      </>
    );
  const accounts = loadAccounts();
  return (
    <>
      <PageTitle>Transactions</PageTitle>
      <DemoSpending
        {...loadSpending({ loadCashFlow, loadMonth })}
        accounts={accounts}
      />
      <p className="mt-8 mb-6 text-sm text-muted">
        Category edits are not available yet in this demo.
      </p>
      <Suspense fallback={<Loading name="Transactions" />}>
        <Transactions accounts={accounts} />
      </Suspense>
    </>
  );
}
