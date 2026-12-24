"use client";

import type { components } from "@finance/api-client";
import { Landmark } from "lucide-react";
import Link from "next/link";
import { loadAccounts } from "../../accounts";
import { ACCOUNT_TYPE_LABELS } from "../account-balance-card-format";
import { formatExactAmount, UNAVAILABLE } from "../charts/charts-format";
import {
  getAccountTypeLabel,
  getAccountTypeOptions,
} from "../manual-accounts/manual-accounts.validation";
import { Report } from "../report";
import { EmptyState } from "../shell/page-parts";
import {
  amountDirection,
  formatTransactionDate,
} from "../transactions/transactions.format";

type Account = components["schemas"]["DemoAccount"];
const labels: Partial<Record<Account["kind"], string>> = ACCOUNT_TYPE_LABELS;
const debts = getAccountTypeOptions("debt");

function balanceLabel({ kind, balance }: Account) {
  if (!balance || balance.amount === null) return UNAVAILABLE;
  const { amount, currency } = balance;
  const debt = debts.some(({ value }) => value === kind);
  const money = formatExactAmount(
    debt ? amount.replace(/^-/, "") : amount,
    currency,
    "en-US",
  );
  if (!money) return UNAVAILABLE;
  if (debt) {
    const direction = amountDirection(amount);
    if (direction === "in") return money + " owed";
    if (direction === "out") return money + " credit in your favor";
  }
  return money;
}

function AccountRow({ account }: { account: Account }) {
  const { name, kind, balance, archived_at } = account;
  return (
    <li className="py-5 sm:flex sm:items-center sm:justify-between sm:gap-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">{name}</h2>
        <p className="text-sm text-muted">
          {labels[kind] ?? getAccountTypeLabel(kind)}
          {archived_at && " · Archived"}
        </p>
        {kind === "investment" && (
          <Link
            href="/investments"
            className="inline-flex min-h-11 items-center text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          >
            View investments
          </Link>
        )}
      </div>
      <div className="mt-2 sm:mt-0 sm:text-right">
        <p className="text-xl font-semibold tabular-nums">
          {balanceLabel(account)}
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
    </li>
  );
}

export function Accounts({
  accounts,
}: {
  accounts: ReturnType<typeof loadAccounts>;
}) {
  return (
    <Report initial={accounts} load={loadAccounts} name="Accounts">
      {(items) =>
        items.length === 0 ? (
          <EmptyState icon={Landmark} title="No accounts">
            There are no accounts in this demo yet.
          </EmptyState>
        ) : (
          <ul
            aria-label="Accounts"
            className="divide-y divide-ink/10 rounded-3xl border border-ink/10 bg-white px-4 wrap-anywhere sm:px-6"
          >
            {items.map((account) => (
              <AccountRow key={account.id} account={account} />
            ))}
          </ul>
        )
      }
    </Report>
  );
}
