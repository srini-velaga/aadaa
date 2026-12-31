import { InvestmentAccounts } from "../../components/investments/accounts";
import {
  loadHoldings,
  loadInvestments,
  loadPortfolio,
} from "../../investments";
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
  searchParams: Promise<{ account_id?: string | string[] }>;
}) {
  const config = signInConfig();
  if (config) return <PrivateInvestments config={config} />;
  const { account_id } = await searchParams;
  const asked = typeof account_id === "string" ? account_id : undefined;
  return (
    <InvestmentAccounts
      // Another account in the address is another start.
      key={asked}
      source={{
        loadInvestments: loadInvestments.bind(null, asked),
        loadHoldings,
        loadPortfolio,
      }}
      found={loadInvestments(asked)}
    />
  );
}
