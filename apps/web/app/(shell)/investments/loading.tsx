import {
  InvestmentsTitle,
  LoadingInvestments,
} from "../../components/investments/accounts";

export default function Loading() {
  return (
    <>
      <InvestmentsTitle />
      <LoadingInvestments announce={false} />
    </>
  );
}
