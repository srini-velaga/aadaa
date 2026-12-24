import { Landmark } from "lucide-react";
import { EmptyState, PageTitle } from "../../components/shell";

export const metadata = {
  title: "Accounts · Folio",
  description: "Your accounts in one place.",
};

export default function AccountsPage() {
  return (
    <>
      <PageTitle>Accounts</PageTitle>
      <EmptyState icon={Landmark} title="No account list yet">
        The account list is not available yet. For now, check the overview for
        the demo account.
      </EmptyState>
    </>
  );
}
