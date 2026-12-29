import { LoadingInvestments } from "../../components/investments/accounts";
import { PageTitle } from "../../components/shell";

export default function Loading() {
  return (
    <>
      <PageTitle inMenu={false}>Investments</PageTitle>
      <LoadingInvestments announce={false} />
    </>
  );
}
