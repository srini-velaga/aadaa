import type { components } from "@finance/api-client";
import Link from "next/link";
import type { ReactNode } from "react";
import {
  ABOUT_THE_RANGE,
  Coverage,
  PossibleCopies,
  type AccountNames,
} from "./coverage";
import { NetWorth, NetWorthFrame } from "./net-worth";

type Overview = components["schemas"]["Overview"];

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
          {past && <NetWorth report={report} accounts={accounts} />}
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
  // Those speak of the known balances alone, and the hills show more than that.
  const warnings = report.warnings.filter(
    ({ code }) => !ABOUT_THE_RANGE.has(code),
  );
  return (
    <section aria-label="Balances" className="grid grid-cols-1 gap-4">
      <NetWorth report={report} accounts={accounts}>
        <PossibleCopies warnings={report.warnings} />
        <Coverage
          report={report.estimated_history ? { ...report, warnings } : report}
          accounts={accounts}
        />
      </NetWorth>
    </section>
  );
}
