import { InvestmentAccounts } from "../../components/investments/accounts";
import { PageTitle } from "../../components/shell";
import { loadHoldings, loadInvestments } from "../../investments";
import { signInConfig } from "../../session/config";
import { PrivateInvestments } from "./private-investments";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Investments · aadaa",
  description: "Holdings across your accounts.",
};

export default async function InvestmentsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const { account_id } = await searchParams;
  const config = signInConfig();
  return (
    <>
      <PageTitle inMenu={false}>Investments</PageTitle>
      {config ? (
        <PrivateInvestments config={config} />
      ) : (
        <InvestmentAccounts
          source={{ loadInvestments, loadHoldings }}
          accounts={loadInvestments()}
          wanted={typeof account_id === "string" ? account_id : undefined}
        />
      )}
    </>
  );
}
