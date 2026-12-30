"use client";

import type { components } from "@finance/api-client";
import { ChevronRight } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { loadRewards } from "../../accounts";
import { Groups } from "../accounts/accounts";
import { balanceLabel } from "../accounts/balance-label";
import { holdsCash } from "../cash-ahead/model";
import { FORECAST } from "../cash-flow-view/return";
import { Rewards, CardRewards } from "../card-rewards/rewards";
import type { Source } from "../card-rewards/model";
import {
  InvestmentAccount,
  type InvestmentsSource,
} from "../investments/accounts";
import { BalanceHistory } from "../manual-accounts/balance-history";
import type { ManualBalanceSnapshot } from "../manual-accounts/manual-accounts.types";
import { getAccountTypeLabel } from "../manual-accounts/manual-accounts.validation";
import { Section, useRequest } from "../report";
import { formatTransactionDate as date } from "../transactions/transactions.format";
import { linkClass } from "./tile";

type Account = components["schemas"]["DemoAccount"] &
  Partial<Pick<components["schemas"]["Account"], "mask">>;
export interface DetailSource extends Pick<InvestmentsSource, "loadHoldings"> {
  loadHistory?: (id: string) => Promise<ManualBalanceSnapshot[] | null>;
  rewards?: Source;
  /** Before a link to what the account will hold. Left out where nobody knows. */
  openCashAhead?: (id: string) => void;
}
type Open = {
  id: string;
  holdings?: ReturnType<DetailSource["loadHoldings"]>;
  history?: Promise<ManualBalanceSnapshot[] | null>;
};

const demoRewards = { load: loadRewards };

function History({
  account,
  initial,
  load,
}: {
  account: Account;
  initial: NonNullable<Open["history"]>;
  load: NonNullable<DetailSource["loadHistory"]>;
}) {
  return (
    <Section
      {...useRequest(initial, () => load(account.id))}
      name={`History for ${account.name}`}
      fallback={
        <p role="status" className="min-h-24">
          Loading history…
        </p>
      }
    >
      {(rows) => (
        <BalanceHistory balanceHistory={rows} accountType={account.kind} />
      )}
    </Section>
  );
}

function Details({
  account,
  open,
  source,
}: {
  account: Account;
  open: Open;
  source: DetailSource;
}) {
  const { id, name, kind, institution_name, mask, balance } = account;
  return (
    <div className="grid grid-cols-1 gap-4 pb-5">
      <p className="text-sm text-muted">
        {[
          getAccountTypeLabel(kind),
          institution_name,
          mask && `•••• ${mask}`,
          account.source === "manual"
            ? "Manual"
            : source.loadHistory
              ? "Bank"
              : "Demo",
          account.currency,
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
      {kind === "credit_card" && !account.archived_at && (
        <CardRewards id={id} />
      )}
      {source.openCashAhead && holdsCash(account) && (
        <Link
          href={FORECAST}
          prefetch={false}
          onNavigate={() => source.openCashAhead?.(id)}
          className={`inline-flex min-h-11 w-fit items-center text-sm font-semibold ${linkClass}`}
        >
          Next 30 days
        </Link>
      )}
      {open.holdings && (
        <InvestmentAccount
          inline
          alone
          account={{ name, holdings: open.holdings }}
          load={() => source.loadHoldings(id)}
        />
      )}
      {open.history && source.loadHistory ? (
        <details>
          <summary className="min-h-11 cursor-pointer py-3 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2">
            Balance history
          </summary>
          <History
            account={account}
            initial={open.history}
            load={source.loadHistory}
          />
        </details>
      ) : (
        balance && (
          <p className="text-sm text-muted">
            Latest entry · {date(balance.as_of)}
            {balance.note && ` · ${balance.note}`}
          </p>
        )
      )}
    </div>
  );
}

export function AccountGroups({
  accounts,
  report,
  source,
}: {
  accounts: readonly Account[];
  report: components["schemas"]["Overview"] | null;
  source: DetailSource;
}) {
  const [open, setOpen] = useState<Open>();
  const [cards, setCards] = useState(false);
  function toggle({ id, kind, archived_at }: Account) {
    if (open?.id === id) {
      setOpen(undefined);
      return;
    }
    if (kind === "credit_card" && !archived_at) setCards(true);
    setOpen({
      id,
      history: source.loadHistory?.(id).catch(() => null),
      holdings:
        kind === "investment"
          ? source.loadHoldings(id).catch(() => null)
          : undefined,
    });
  }

  return (
    <div className="grid grid-cols-1 gap-4 wrap-anywhere tabular-nums">
      <Rewards
        source={source.rewards ?? demoRewards}
        cards={cards ? "overview" : ""}
      >
        <Groups
          accounts={accounts}
          report={report}
          row={(account, leftOut) => {
            const { id, name, kind, balance, archived_at } = account;
            const expanded = open?.id === id;
            const exceptions = [
              archived_at ? "Archived" : leftOut ? "Not in net worth" : null,
              leftOut && account.currency !== "USD" && account.currency,
              balance &&
                balance.as_of !== report?.day &&
                `As of ${date(balance.as_of)}`,
            ].filter(Boolean);
            return (
              <li key={id}>
                <button
                  type="button"
                  onClick={() => toggle(account)}
                  aria-expanded={expanded}
                  className="group flex min-h-14 w-full items-center gap-2 rounded-xl py-3 text-left hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2"
                >
                  <span className="min-w-0 grow font-semibold">
                    {name}
                    {exceptions.length > 0 && (
                      <span className="block text-sm font-normal text-muted">
                        {exceptions.join(" · ")}
                      </span>
                    )}
                  </span>
                  <span
                    className={`max-w-[60%] shrink-0 text-right font-semibold ${balance?.amount == null ? "text-muted" : ""}`}
                  >
                    {balanceLabel(kind, balance)}
                  </span>
                  <ChevronRight
                    aria-hidden
                    size={16}
                    className="shrink-0 group-aria-expanded:rotate-90"
                  />
                </button>
                {expanded && (
                  <Details account={account} open={open} source={source} />
                )}
              </li>
            );
          }}
        />
      </Rewards>
    </div>
  );
}
export function AccountLinks({ signedIn }: { signedIn: boolean }) {
  return (
    <div className="flex flex-wrap justify-end gap-x-5 text-sm font-semibold">
      <Link
        prefetch={false}
        href="/accounts"
        className={`inline-flex min-h-11 items-center ${linkClass}`}
      >
        {signedIn ? "Add or manage accounts and banks" : "View accounts"}
      </Link>
      <Link
        prefetch={false}
        href="/investments"
        className={`inline-flex min-h-11 items-center ${linkClass}`}
      >
        View investments
      </Link>
    </div>
  );
}
