import type { components } from "@finance/api-client";
import {
  CreditCard,
  Landmark,
  PiggyBank,
  TrendingUp,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import type { ReactNode } from "react";
import { ACCOUNT_TYPE_LABELS } from "../account-balance-card-format";
import { balanceLabel } from "../accounts/balance-label";
import { getAccountTypeLabel } from "../manual-accounts/manual-accounts.validation";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { ABOUT_THE_RANGE, Coverage, type AccountNames } from "./coverage";
import { Tile } from "./tile";
import { money } from "./format";

/** The part that the demo and signed-in lists share. */
export type Account = components["schemas"]["DemoAccount"];
type Overview = components["schemas"]["Overview"];

const labels: Partial<Record<Account["kind"], string>> = ACCOUNT_TYPE_LABELS;
const icons: Partial<Record<Account["kind"], LucideIcon>> = {
  savings: PiggyBank,
  credit_card: CreditCard,
  investment: TrendingUp,
  cash: Wallet,
};

function Row({ account: { name, kind, balance } }: { account: Account }) {
  const Icon = icons[kind] ?? Landmark;
  return (
    <li className="flex min-h-15 items-center gap-3 py-1.5">
      <span
        aria-hidden="true"
        className="grid size-10 shrink-0 place-items-center rounded-xl bg-other-tint text-other-text"
      >
        <Icon size={20} />
      </span>
      <span className="flex min-w-0 grow flex-wrap items-center justify-between gap-x-3">
        <span className="min-w-0 grow basis-32">
          <span className="block font-semibold">{name}</span>
          <span className="block text-sm text-muted">
            {labels[kind] ?? getAccountTypeLabel(kind)}
            {balance && (
              <>
                {balance.amount === null ? " · Unknown on " : " · "}
                <time dateTime={balance.as_of}>{date(balance.as_of)}</time>
              </>
            )}
          </span>
        </span>
        <span
          className={`ml-auto text-right font-semibold tabular-nums ${balance?.amount ? "" : "text-muted"}`}
        >
          {balanceLabel(kind, balance)}
        </span>
      </span>
    </li>
  );
}

/** The two sides of net worth, and what they leave out. */
export function Totals({
  report,
  accounts,
}: {
  report: Overview;
  accounts: AccountNames;
}) {
  const copies = report.warnings.find(({ code }) => code === "possible_copies");
  // These two figures have no range.
  const warnings = report.warnings.filter(
    ({ code }) => !ABOUT_THE_RANGE.has(code),
  );
  return (
    <>
      {copies && <p className="mb-3 text-sm text-warning">{copies.message}</p>}
      <dl className="flex flex-wrap justify-between gap-x-6 gap-y-1 border-t border-ink/10 pt-4">
        {(["assets", "debts"] as const).map((side) => (
          <div key={side} className="flex flex-wrap gap-x-2">
            <dt className="capitalize">{side}</dt>
            <dd className="figure font-semibold tabular-nums">
              {money(report[side])}
            </dd>
          </div>
        ))}
      </dl>
      <div className="mt-2">
        <Coverage report={{ ...report, warnings }} accounts={accounts} />
      </div>
    </>
  );
}

export function Accounts({
  accounts,
  children,
}: {
  accounts: readonly Account[];
  /** Assets and debts, which another request answers. */
  children: ReactNode;
}) {
  const active = accounts.filter(({ archived_at }) => archived_at === null);
  if (active.length === 0) return null;
  return (
    <Tile
      name="Accounts"
      note="Latest balances"
      link={{ href: "/accounts", label: "All accounts" }}
    >
      <ul aria-label="Accounts" className="mt-3">
        {active.map((account) => (
          <Row key={account.id} account={account} />
        ))}
      </ul>
      <div className="mt-auto min-h-29 pt-4">{children}</div>
    </Tile>
  );
}
