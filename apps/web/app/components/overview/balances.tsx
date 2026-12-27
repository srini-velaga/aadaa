import type { components } from "@finance/api-client";
import Link from "next/link";
import type { ReactNode } from "react";
import {
  accountName,
  formatTransactionDate as date,
} from "../transactions/transactions.format";
import {
  ABOUT_THE_RANGE,
  Coverage,
  PossibleCopies,
  type AccountNames,
} from "./coverage";
import { NetWorth, NetWorthFrame } from "./net-worth";

type Schema = components["schemas"];
type Overview = Schema["Overview"];

function Card({ children }: { children: ReactNode }) {
  return (
    <div className="rounded-[1.75rem] bg-white p-5 sm:p-7">{children}</div>
  );
}

function FirstStep({
  archived,
  warnings,
}: { archived: boolean } & Pick<Overview, "warnings">) {
  // The hills of archived accounts follow, and a page has one colored scene.
  const Tile = archived ? Card : NetWorthFrame;
  return (
    <Tile>
      <div className="space-y-3">
        <h2 className="font-extrabold text-3xl tracking-tight">
          {archived ? "No active accounts" : "Start with an account"}
        </h2>
        <p>
          {archived && "Your accounts are archived. "}
          Add an account and its balance to see your net worth here.
        </p>
        <PossibleCopies warnings={warnings} />
        <Link
          href="/accounts"
          className="inline-flex min-h-11 items-center rounded-full bg-action px-5 font-semibold text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          Add an account
        </Link>
      </div>
    </Tile>
  );
}

/** Folded away, because the dashed line is enough at a glance. */
function AboutTheEstimate({
  estimate: { left_out, reported_from },
  accounts,
}: {
  estimate: Schema["EstimatedHistory"];
  accounts: AccountNames;
}) {
  const names = left_out.map((id) => accountName(id, accounts));
  return (
    <>
      <p>
        The dashed line is worked out from your transactions up to{" "}
        {date(reported_from)}. A missing one makes every earlier day wrong.
      </p>
      {accounts && names.length > 0 && (
        <p>
          Not in the hills, because past balances are not known:{" "}
          {new Intl.ListFormat("en-US").format(names)}.
        </p>
      )}
    </>
  );
}

export function Balances({
  report,
  accounts,
  signedIn = false,
}: {
  report: Overview;
  accounts: AccountNames;
  signedIn?: boolean;
}) {
  if (report.coverage.total === 0) {
    if (signedIn) {
      const past = report.history.some(({ amount }) => amount !== null);
      return (
        <>
          <FirstStep archived={past} warnings={report.warnings} />
          {past && <NetWorth report={report} />}
        </>
      );
    }
    return (
      <NetWorthFrame>
        <h2 className="font-extrabold text-3xl tracking-tight">
          No accounts yet
        </h2>
      </NetWorthFrame>
    );
  }
  // An API from before RKI-188 does not send it.
  const estimate = report.estimated_history ?? null;
  // Those speak of the known balances alone, and the hills show more than that.
  const warnings = report.warnings.filter(
    ({ code }) => !ABOUT_THE_RANGE.has(code),
  );
  return (
    <section aria-label="Balances" className="grid grid-cols-1 gap-4">
      <NetWorth report={report}>
        <PossibleCopies warnings={report.warnings} />
        <Coverage
          report={estimate ? { ...report, warnings } : report}
          accounts={accounts}
        >
          {estimate && (
            <AboutTheEstimate estimate={estimate} accounts={accounts} />
          )}
        </Coverage>
      </NetWorth>
    </section>
  );
}
