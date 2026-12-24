import { Loading } from "../../components/report";
import { PageTitle } from "../../components/shell";

export default function LoadingTransactions() {
  return (
    <>
      <PageTitle>Transactions</PageTitle>
      <Loading name="Transactions" announce={false} />
    </>
  );
}
