import { Loading } from "../../../components/report";
import { PageTitle } from "../../../components/shell";
import { PendingSpending } from "../../../components/spending/monthly-spending";

export default function LoadingTransactions() {
  return (
    <>
      <PageTitle>Transactions</PageTitle>
      <PendingSpending />
      <div className="mt-8">
        <Loading name="Transactions" announce={false} />
      </div>
    </>
  );
}
