"use client";

import type { components } from "@finance/api-client";
import { Landmark } from "lucide-react";
import { Suspense, use, type ReactNode } from "react";
import { loadAccounts } from "../../accounts";
import { loadOverview } from "../../overview";
import { ACCOUNT_TYPE_LABELS } from "../account-format";
import { CardRewards } from "../card-rewards/rewards";
import { AccountIcon } from "../account-icon";
import { LoadingScene, SceneFrame } from "../fields/field-scene";
import { getAccountTypeLabel } from "../manual-accounts/manual-accounts.validation";
import { coverageText } from "../overview/coverage";
import { Tile } from "../overview/tile";
import { Section, useAnswer, useRequest } from "../report";
import { EmptyState } from "../shell/page-parts";
import { SCENE_NOTE_CLASS } from "../fields/scene-note";
import { formatTransactionDate } from "../transactions/transactions.format";
import { AccountsScene } from "./accounts-scene";
import { balanceLabel, isDebt } from "./balance-label";
import { type AccountGroup, accountTotals } from "./totals";

type Account = components["schemas"]["DemoAccount"];
type RenderRow = (account: Account, leftOut: boolean) => ReactNode;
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
  row,
}: {
  row?: RenderRow;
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
      sum={!row && (!investments || accounts.length > 1) ? total : null}
      action={
        row &&
        total && <p className="ml-auto pr-6 text-right font-bold">{total}</p>
      }
      link={
        investments && !row
          ? { href: "/investments", label: "View investments" }
          : undefined
      }
    >
      <ul aria-label={name} className="mt-2 -mb-3 divide-y divide-ink/10">
        {accounts.map((account) =>
          row ? (
            row(account, !!leftOut?.has(account.id))
          ) : (
            <AccountRow
              key={account.id}
              account={account}
              leftOut={
                leftOut !== null &&
                (account.archived_at !== null || leftOut.has(account.id))
              }
            />
          ),
        )}
      </ul>
    </Tile>
  );
}

/** One tile per group. The first is often the longest, so it has a column of its own. */
export function Groups({
  row,
  accounts,
  report,
}: {
  accounts: readonly Account[];
  report: Overview | null;
  row?: RenderRow;
}) {
  const { groups, sides } = accountTotals(accounts, report);
  const leftOut =
    report &&
    new Set([...report.coverage.unavailable, ...report.coverage.unsupported]);
  const [first, ...rest] = groups.map((group) => (
    <GroupTile row={row} key={group.id} group={group} leftOut={leftOut} />
  ));
  if (row)
    return (
      <>
        {first}
        {rest}
        {report && !sides && (
          <p className="text-sm text-muted">
            Group totals are unavailable because the balances and net worth
            don’t match.
          </p>
        )}
      </>
    );
  return (
    <div
      className={`grid grid-cols-1 items-start gap-4 wrap-anywhere ${rest.length > 0 ? "lg:grid-cols-2" : ""}`}
    >
      {first}
      {rest.length > 0 && <div className="grid grid-cols-1 gap-4">{rest}</div>}
    </div>
  );
}

/** The accounts don't wait for the totals. */
function KnownGroups({
  accounts,
  request,
}: {
  accounts: readonly Account[];
  request: ReturnType<typeof loadOverview>;
}) {
  return <Groups accounts={accounts} report={use(request)} />;
}

/** Route fallbacks show the same scene. Only the page announces it. */
export function LoadingAccounts({ announce }: { announce?: boolean }) {
  return (
    <LoadingScene
      size="low"
      title="What you have"
      name="accounts"
      announce={announce}
    />
  );
}

/** Keeps the places of the debts and of the note, so that the accounts stay put. */
export function LoadingTotals({
  owes,
  children,
}: {
  owes: boolean;
  /** The note of the page that shows it. */
  children: ReactNode;
}) {
  return (
    <>
      <LoadingScene
        size="low"
        title="What you have"
        name="totals"
        band={owes && <div className="h-23.5 bg-night sm:h-22" />}
      />
      {children}
    </>
  );
}

export function FailedScene({ children }: { children: ReactNode }) {
  return (
    <SceneFrame size="low">
      <div className="max-w-xl">{children}</div>
    </SceneFrame>
  );
}

export function Accounts({
  accounts,
  overview,
}: {
  accounts: ReturnType<typeof loadAccounts>;
  overview: ReturnType<typeof loadOverview>;
}) {
  const list = useRequest(accounts, loadAccounts);
  const totals = useRequest(overview, loadOverview);
  const report = useAnswer(totals.request);
  function retry() {
    list.retry();
    // Both ask the same API, so they often fail together.
    if (report === null) totals.retry();
  }
  return (
    <Section
      {...list}
      retry={retry}
      name="Accounts"
      fallback={<LoadingAccounts />}
      failureWrapper={FailedScene}
    >
      {(items) =>
        items.length === 0 ? (
          <EmptyState icon={Landmark} title="No accounts">
            There are no accounts in this demo yet.
          </EmptyState>
        ) : (
          <div className="relative grid grid-cols-1 gap-4">
            <Section
              {...totals}
              name="Totals"
              fallback={
                <LoadingTotals
                  owes={items.some(
                    ({ kind, archived_at }) =>
                      isDebt(kind) && archived_at === null,
                  )}
                >
                  <p className={SCENE_NOTE_CLASS.beside + " min-h-lh"} />
                </LoadingTotals>
              }
              failureWrapper={FailedScene}
            >
              {(found) => (
                <>
                  <AccountsScene accounts={items} report={found} />
                  <p className={SCENE_NOTE_CLASS.beside}>
                    {coverageText(found)}
                  </p>
                </>
              )}
            </Section>
            <Suspense fallback={<Groups accounts={items} report={null} />}>
              <KnownGroups accounts={items} request={totals.request} />
            </Suspense>
          </div>
        )
      }
    </Section>
  );
}
