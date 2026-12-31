"use client";

import type { components } from "@finance/api-client";
import { ChevronRight, Plus } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, type ReactNode } from "react";
import { AccountIcon } from "../account-icon";
import { isDebt } from "../accounts/balance-label";
import { AccountsLink, useAccountsSheet } from "../accounts/sheet-state";
import { accountTotals, type AccountGroup } from "../accounts/totals";
import { getAccountTypeLabel } from "../manual-accounts/manual-accounts.validation";
import { EMPTY_TRANSACTION_FILTERS } from "../transactions/transactions.filters";
import { amountDirection } from "../transactions/transactions.format";
import { PRIMARY_BUTTON_CLASS } from "../transactions/transactions.styles";
import { transactionUrl } from "../../(shell)/transactions/filters";
import { money, shortDate } from "./format";
import type { OpenTransactions } from "./period";
import { RowContent, rowsClass, Tile } from "./tile";

type Schema = components["schemas"];
type Account = Schema["DemoAccount"] &
  Partial<Pick<Schema["Account"], "continued_by">>;

export interface AccountLinks {
  sessionId?: string | null;
  /** Left out in the demo, where the address says what to show. */
  openTransactions?: OpenTransactions;
  openInvestment?: (id: string) => void;
}

/** More than this many rows are easier to read in groups. */
const PLAIN_ROWS = 6;

/**
 * The accounts that the total counts now. A typed-in one goes on counting after it was
 * archived, until the bank's account that takes over from it has had a balance. From then
 * on the total misses that one when its latest balance is unknown.
 */
export function currentAccounts(
  accounts: readonly Account[],
  missed: ReadonlySet<string> = new Set(),
): Account[] {
  const byId = new Map(accounts.map((account) => [account.id, account]));
  const waiting = new Map(
    accounts.flatMap(({ id, archived_at, continued_by }) => {
      const next = byId.get(continued_by ?? "");
      return archived_at &&
        next &&
        !next.archived_at &&
        !next.balance?.amount &&
        !missed.has(next.id)
        ? [[id, next.id] as const]
        : [];
    }),
  );
  const later = new Set(waiting.values());
  return accounts
    .filter(({ id, archived_at }) =>
      archived_at ? waiting.has(id) : !later.has(id),
    )
    .map((account) => ({ ...account, archived_at: null }));
}

/** What is owed is said beside the type, so that the amounts stay in line. */
function described({ kind, balance }: Account) {
  const direction = balance?.amount ? amountDirection(balance.amount) : null;
  const label = getAccountTypeLabel(kind);
  if (!isDebt(kind) || !direction || direction === "none") return label;
  return `${label} · ${direction === "in" ? "Owed" : "Credit in your favor"}`;
}

function amountOf({ kind, balance, source }: Account, arriving: boolean) {
  const amount = balance?.amount ?? null;
  if (amount === null && arriving) return "Updating…";
  // Nobody else can fill it in.
  if (amount === null && source === "manual") return "Balance unknown";
  return money(
    amount && isDebt(kind) ? amount.replace(/^-/, "") : amount,
    balance?.currency,
  );
}

// Only an opaque marker goes in history, and the account stays in this tab's memory.
let left: { id: string; owner?: string | null; account: string } | undefined;

function rememberRow(owner: AccountLinks["sessionId"], account: string) {
  const id = crypto.randomUUID();
  left = { id, owner, account };
  history.replaceState({ ...history.state, accountRow: id }, "");
}

const rowClass =
  "group flex min-h-16 w-full items-center gap-3 rounded-2xl py-3 text-left hover:bg-page focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

function AccountRow({
  account,
  exceptions,
  links,
  arriving,
}: {
  account: Account;
  arriving: boolean;
  exceptions: string[];
  links: AccountLinks;
}) {
  const { id, name, kind, balance } = account;
  const content = (
    <RowContent
      icon={<AccountIcon kind={kind} />}
      name={name}
      about={[described(account), ...exceptions].join(" · ")}
      amount={amountOf(account, arriving)}
      tone={balance?.amount == null ? "text-muted" : ""}
      arrow
    />
  );
  // Nothing is bought from a home or a car, so its row leads to its own details.
  if (kind === "other_asset")
    return (
      <AccountsLink data-account={id} className={rowClass}>
        {content}
      </AccountsLink>
    );
  const filters = { ...EMPTY_TRANSACTION_FILTERS, accountId: id };
  const { sessionId, openTransactions, openInvestment } = links;
  const invested = kind === "investment";
  const href = invested
    ? "/investments" + (openInvestment ? "" : `?account_id=${id}`)
    : openTransactions
      ? "/transactions"
      : transactionUrl(filters);
  return (
    <Link
      prefetch={false}
      data-account={id}
      href={href}
      onNavigate={() => {
        rememberRow(sessionId, id);
        if (invested) openInvestment?.(id);
        else openTransactions?.(filters);
      }}
      className={rowClass}
    >
      {content}
    </Link>
  );
}

function List({ name, children }: { name: string; children: ReactNode }) {
  return (
    <ul aria-label={name} className="divide-y divide-ink/10">
      {children}
    </ul>
  );
}

function sumLabel({ id, sum }: AccountGroup<Account>) {
  if (sum === null) return null;
  if (id !== "debts") return money(sum);
  const owed = amountDirection(sum) !== "out";
  return `${money(sum.replace(/^-/, ""))} ${owed ? "owed" : "in your favor"}`;
}

const wayClass =
  "inline-flex min-h-11 items-center gap-1 rounded-lg text-sm font-semibold text-action underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

/** The accounts of the summary above, each a way to what happened in it. */
export function AccountsTile({
  accounts,
  report,
  links,
  signedIn,
  arriving,
}: {
  accounts: readonly Account[];
  /** Those whose first balance is on its way. */
  arriving?: ReadonlySet<string>;
  /** Null when the total is not known. */
  report: Schema["Overview"] | null;
  links: AccountLinks;
  signedIn: boolean;
}) {
  const sheet = useAccountsSheet();
  const list = useRef<HTMLDivElement>(null);
  const { sessionId } = links;
  useEffect(() => {
    if (
      !left ||
      left.owner !== sessionId ||
      left.id !== history.state?.accountRow
    )
      return;
    list.current
      ?.querySelector<HTMLElement>(`[data-account="${left.account}"]`)
      ?.focus();
  }, [sessionId]);
  const leftOut = new Set(
    report && [...report.coverage.unavailable, ...report.coverage.unsupported],
  );
  const current = currentAccounts(accounts, leftOut);
  const { groups, sides } = accountTotals(current, report);
  // The summary above says so already.
  if (current.length === 0) return null;
  const rows = (some: readonly Account[]) =>
    some.map((account) => {
      const { id, balance, currency } = account;
      const exceptions = [
        balance?.amount != null && leftOut.has(id) && "Not in net worth",
        leftOut.has(id) && currency !== "USD" && currency,
        balance &&
          report &&
          balance.as_of !== report.day &&
          `As of ${shortDate(balance.as_of, report.day)}`,
      ].filter((text) => typeof text === "string");
      return (
        <li key={id}>
          <AccountRow
            account={account}
            exceptions={exceptions}
            links={links}
            arriving={!!arriving?.has(id)}
          />
        </li>
      );
    });
  return (
    <Tile
      name="Accounts"
      action={
        signedIn && (
          <button
            type="button"
            onClick={() => sheet?.add()}
            className={PRIMARY_BUTTON_CLASS + " self-center"}
          >
            <Plus size={16} aria-hidden />
            Add account
          </button>
        )
      }
    >
      <div ref={list} className={"mt-2 " + rowsClass}>
        {current.length > PLAIN_ROWS ? (
          groups.map((group) => (
            <div key={group.id} className="mt-3 first:mt-0">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 text-sm text-muted">
                <h3 className="font-semibold">{group.name}</h3>
                {/* Of one row it would only say the same again. */}
                {group.accounts.length > 1 && <p>{sumLabel(group)}</p>}
              </div>
              <List name={group.name}>{rows(group.accounts)}</List>
            </div>
          ))
        ) : (
          <List name="Accounts">
            {rows(groups.flatMap((group) => group.accounts))}
          </List>
        )}
      </div>
      {report && !sides && (
        <p className="mt-2 text-sm text-muted">
          These balances and the total above were read at different times.
        </p>
      )}
      <div className="mt-1 -mb-2 flex flex-wrap gap-x-6">
        <AccountsLink className={wayClass}>
          {signedIn ? "Manage banks & accounts" : "Account details"}
          <ChevronRight size={16} aria-hidden />
        </AccountsLink>
        {/* With one, its row already leads to everything. */}
        {current.filter(({ kind }) => kind === "investment").length > 1 && (
          <Link prefetch={false} href="/investments" className={wayClass}>
            All investments
            <ChevronRight size={16} aria-hidden />
          </Link>
        )}
      </div>
    </Tile>
  );
}
