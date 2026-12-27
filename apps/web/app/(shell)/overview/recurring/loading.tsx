import {
  RecurringTitle,
  PendingPayments,
} from "../../../components/overview/recurring";
export default function Loading() {
  return (
    <>
      <RecurringTitle />
      <PendingPayments announce={false} />
    </>
  );
}
