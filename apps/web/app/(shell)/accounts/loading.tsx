import { Loading } from "../../components/report";
import { PageTitle } from "../../components/shell";

export default function LoadingAccounts() {
  return (
    <>
      <PageTitle>Accounts</PageTitle>
      <Loading name="Accounts" announce={false} />
    </>
  );
}
