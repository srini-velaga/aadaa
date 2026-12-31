import { PageTitle } from "../../../components/shell";
import { PendingTransactions } from "../../../components/transactions/transaction-results";
export default function LoadingTransactions() {
  return (
    <>
      <PageTitle withButton>Transactions</PageTitle>
      <PendingTransactions announce={false} />
    </>
  );
}
