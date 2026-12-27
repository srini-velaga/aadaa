import {
  RecurringTitle,
  RecurringReport,
} from "../../../components/overview/recurring";
import { loadRecurring } from "../../../overview";
import { signInConfig } from "../../../session/config";
import { PrivateRecurring } from "./private-recurring";

export const metadata = { title: "Recurring payments · aadaa" };
export const dynamic = "force-dynamic";
export default async function RecurringPage({
  searchParams,
}: {
  searchParams: Promise<{ payment?: string | string[] }>;
}) {
  const config = signInConfig();
  const selected = config ? undefined : (await searchParams).payment;
  return (
    <>
      <RecurringTitle />
      {config ? (
        <PrivateRecurring config={config} />
      ) : (
        <RecurringReport
          source={{ load: loadRecurring }}
          initial={loadRecurring()}
          selected={typeof selected === "string" ? selected : undefined}
        />
      )}
    </>
  );
}
