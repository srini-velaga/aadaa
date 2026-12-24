import { Loading } from "../../components/report";
import { PageTitle } from "../../components/shell";

export default function LoadingInvestments() {
  return (
    <>
      <PageTitle>Investments</PageTitle>
      <Loading name="Investments" announce={false} />
    </>
  );
}
