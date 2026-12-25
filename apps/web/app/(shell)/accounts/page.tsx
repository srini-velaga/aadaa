import { loadAccounts } from "../../accounts";
import { Accounts } from "../../components/accounts/accounts";
import { PageTitle } from "../../components/shell";
import { loadOverview } from "../../overview";
import { signInConfig } from "../../session/config";
import { PrivateAccounts } from "./private-accounts";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Accounts · aadaa",
  description: "Your accounts in one place.",
};

export default function AccountsPage() {
  const config = signInConfig();
  return (
    <>
      <PageTitle>Accounts</PageTitle>
      {config ? (
        <PrivateAccounts config={config} />
      ) : (
        <Accounts accounts={loadAccounts()} overview={loadOverview()} />
      )}
    </>
  );
}
