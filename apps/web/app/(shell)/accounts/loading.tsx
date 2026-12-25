import { LoadingAccounts } from "../../components/accounts/accounts";
import { PageTitle } from "../../components/shell";

export default function Loading() {
  return (
    <>
      <PageTitle>Accounts</PageTitle>
      <LoadingAccounts announce={false} />
    </>
  );
}
