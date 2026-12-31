"use client";

import type { components } from "@finance/api-client";
import { Plus } from "lucide-react";
import type { ComponentProps } from "react";
import { AccountsLink, useAccountsSheet } from "../accounts/sheet-state";
import { PRIMARY_BUTTON_CLASS } from "../transactions/transactions.styles";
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
import type { FittedOverview } from "./history-range";
import { NetWorth, NetWorthFrame } from "./net-worth";

type Schema = components["schemas"];
type Overview = Schema["Overview"];

/** Nothing counts, so there is no figure to show. */
function NoAccounts({
  archived,
  signedIn,
  warnings,
}: {
  /** Null when nobody knows, for example because the banks could not be read. */
  archived: boolean | null;
  signedIn: boolean;
} & Pick<Overview, "warnings">) {
  const sheet = useAccountsSheet();
  return (
    <NetWorthFrame>
      <div className="space-y-3">
        <h2 className="text-3xl font-extrabold tracking-tight">
          {archived === false ? "No accounts yet" : "No active accounts"}
        </h2>
        {signedIn && (
          <p>
            {archived
              ? "Your accounts are archived. Add one, or bring one back."
              : "Add one to see your money in one place."}
          </p>
        )}
        <PossibleCopies warnings={warnings} />
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          {signedIn && (
            <button
              type="button"
              onClick={() => sheet?.add()}
              className={PRIMARY_BUTTON_CLASS}
            >
              <Plus size={16} aria-hidden />
              Add account
            </button>
          )}
          {archived !== false && (
            <AccountsLink className="inline-flex min-h-11 items-center font-semibold underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2">
              {!signedIn
                ? "Account details"
                : archived
                  ? "Restore an account"
                  : "Manage banks & accounts"}
            </AccountsLink>
          )}
        </div>
      </div>
    </NetWorthFrame>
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

/** What is missing, in as few words as say it while the rest is closed. */
function missingFrom(
  { unavailable, unsupported }: Overview["coverage"],
  accounts: AccountNames,
  arriving?: ReadonlySet<string>,
) {
  const count = unavailable.length + unsupported.length;
  if (count > 1) return `${count} accounts are not included`;
  const id = [...unavailable, ...unsupported][0];
  const name = accounts?.find((account) => account.id === id)?.name;
  if (!name) return "1 account is not included";
  if (arriving?.has(id)) return `${name} balance pending`;
  return unsupported.length ? `${name} is not in USD` : `${name} unavailable`;
}

export function Balances({
  report,
  accounts,
  archived,
  signedIn = false,
  tall,
  only,
  arriving,
}: {
  report: FittedOverview;
  accounts: AccountNames;
  /**
   * Whether an owner without active accounts has archived ones. Undefined while that
   * loads, and null when it could not be loaded.
   */
  archived?: boolean | null;
  signedIn?: boolean;
  tall?: boolean;
  only?: ComponentProps<typeof NetWorth>["only"];
  /** The accounts whose first balance is on its way. */
  arriving?: ReadonlySet<string>;
}) {
  if (report.coverage.total === 0 && archived === undefined)
    return <NetWorth />;
  if (report.coverage.total === 0)
    return (
      <NoAccounts
        archived={archived!}
        signedIn={signedIn}
        warnings={report.warnings}
      />
    );
  // Those speak of the known balances alone, and an estimate shows more than that.
  const warnings = report.warnings.filter(
    ({ code }) => !ABOUT_THE_RANGE.has(code),
  );
  const { coverage } = report;
  const partial = coverage.included < coverage.total;
  const about = (estimate: Schema["EstimatedHistory"] | null) => (
    <Coverage
      report={estimate ? { ...report, warnings } : report}
      accounts={accounts}
      summary={
        partial ? missingFrom(coverage, accounts, arriving) : "About this total"
      }
    >
      <p>
        {partial
          ? "This is only what is known. It becomes your net worth once every balance is here."
          : "Cash + investments − debt."}
      </p>
      {estimate && <AboutTheEstimate estimate={estimate} accounts={accounts} />}
    </Coverage>
  );
  return (
    <section aria-label="Balances" className="grid grid-cols-1 gap-4">
      <NetWorth
        report={report}
        tall={tall}
        only={only}
        missing={
          partial
            ? (estimate) => (
                <div className="mt-1 max-w-prose *:text-ink! [&_p]:text-ink!">
                  {about(estimate)}
                </div>
              )
            : undefined
        }
      >
        {(estimate) => (
          <>
            <PossibleCopies warnings={report.warnings} />
            {!partial && about(estimate)}
          </>
        )}
      </NetWorth>
    </section>
  );
}
