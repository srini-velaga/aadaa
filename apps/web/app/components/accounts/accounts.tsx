"use client";

import type { components } from "@finance/api-client";
import { ACCOUNT_TYPE_LABELS } from "../account-format";
import { CardRewards } from "../card-rewards/rewards";
import { AccountIcon } from "../account-icon";
import { getAccountTypeLabel } from "../manual-accounts/manual-accounts.validation";
import { Tile } from "../overview/tile";
import { formatTransactionDate } from "../transactions/transactions.format";
import { balanceLabel } from "./balance-label";
import { type AccountGroup, accountTotals } from "./totals";

type Account = components["schemas"]["DemoAccount"];
type Overview = components["schemas"]["Overview"];

const labels: Partial<Record<Account["kind"], string>> = ACCOUNT_TYPE_LABELS;

function AccountRow({
  account: { id, name, kind, balance, archived_at },
  leftOut,
}: {
  account: Account;
  leftOut: boolean;
}) {
  return (
    <li className="flex min-h-18 flex-wrap items-center gap-x-3.5 gap-y-1 py-3">
      <AccountIcon kind={kind} />
      <div className="flex min-w-0 grow basis-48 flex-wrap items-center justify-between gap-x-4">
        <div className="min-w-0 grow basis-28">
          <h3 className="font-bold">{name}</h3>
          <p className="text-sm text-muted">
            {labels[kind] ?? getAccountTypeLabel(kind)}
            {archived_at && " · Archived"}
            {leftOut && " · Not in the totals"}
          </p>
        </div>
        <div className="ml-auto text-right">
          <p
            className={`text-lg font-bold ${balance?.amount ? "" : "text-muted"}`}
          >
            {balanceLabel(kind, balance)}
          </p>
          {balance && (
            <p className="text-sm text-muted">
              {balance.amount === null ? "Unknown on " : "As of "}
              <time dateTime={balance.as_of}>
                {formatTransactionDate(balance.as_of)}
              </time>
            </p>
          )}
        </div>
      </div>
      {kind === "credit_card" && !archived_at && <CardRewards id={id} />}
    </li>
  );
}

export function GroupTile({
  group: { id, name, accounts, sum },
  leftOut,
}: {
  group: AccountGroup<Account>;
  /** Null when the totals are not known. */
  leftOut: ReadonlySet<string> | null;
}) {
  const investments = id === "investments";
  const total =
    sum === null
      ? null
      : balanceLabel(id === "debts" ? "other_debt" : "other_asset", {
          amount: sum,
          currency: "USD",
        });
  return (
    <Tile
      name={name}
      sum={accounts.length > 1 ? total : null}
      link={
        investments
          ? { href: "/investments", label: "View investments" }
          : undefined
      }
    >
      <ul aria-label={name} className="mt-2 -mb-3 divide-y divide-ink/10">
        {accounts.map((account) => (
          <AccountRow
            key={account.id}
            account={account}
            leftOut={!!leftOut?.has(account.id)}
          />
        ))}
      </ul>
    </Tile>
  );
}

/** One tile per group, and the archived ones closed at the end. */
export function Groups({
  accounts,
  report,
}: {
  accounts: readonly Account[];
  report: Overview | null;
}) {
  const archived = accounts.filter(({ archived_at }) => archived_at !== null);
  const { groups } = accountTotals(
    accounts.filter(({ archived_at }) => archived_at === null),
    report,
  );
  const leftOut =
    report &&
    new Set([...report.coverage.unavailable, ...report.coverage.unsupported]);
  return (
    <div className="grid grid-cols-1 gap-4 wrap-anywhere">
      {groups.map((group) => (
        <GroupTile key={group.id} group={group} leftOut={leftOut} />
      ))}
      {accounts.length === 0 && (
        <p className="rounded-[1.75rem] bg-white p-5 text-muted">
          No accounts yet.
        </p>
      )}
      {archived.length > 0 && (
        <details className="rounded-[1.75rem] bg-white px-5 py-2">
          <summary className="min-h-11 cursor-pointer rounded-lg py-2.5 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
            Archived accounts ({archived.length})
          </summary>
          <ul className="divide-y divide-ink/10">
            {archived.map((account) => (
              <AccountRow key={account.id} account={account} leftOut />
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
