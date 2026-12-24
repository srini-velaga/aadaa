import { loadAccounts } from "../../accounts";
import { Accounts } from "../../components/accounts/accounts";
import { PageTitle } from "../../components/shell";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Accounts · aadaa",
  description: "Your accounts in one place.",
};

export default function AccountsPage() {
  return (
    <>
      <PageTitle>Accounts</PageTitle>
      <Accounts accounts={loadAccounts()} />
    </>
  );
}
