import { InvestmentAccounts } from "../../components/investments/accounts";
import { PageTitle } from "../../components/shell";
import { loadInvestments } from "../../investments";

export const dynamic = "force-dynamic";

export const metadata = {
  title: "Investments · aadaa",
  description: "Holdings across your accounts.",
};

export default function InvestmentsPage() {
  return (
    <>
      <PageTitle>Investments</PageTitle>
      <InvestmentAccounts accounts={loadInvestments()} />
    </>
  );
}
