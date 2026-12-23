"use client";

import { useEffect, useRef, useState } from "react";
import { CheckCircle2 } from "lucide-react";
import { CreateManualAccountForm } from "./create-manual-account-form";
import { ManualAccountItem } from "./manual-account-item";
import type {
  ArchiveManualAccountInput,
  ManualAccountActionResult,
  ManualAccountCallbacks,
  ManualAccountRecord,
} from "./manual-accounts.types";

export type AccountListFilter = "active" | "all" | "archived";

export interface ManualAccountsWorkspaceProps extends ManualAccountCallbacks {
  accounts: readonly ManualAccountRecord[];
  initialFilter?: AccountListFilter;
  defaultBalanceDate?: string;
}

export function ManualAccountsWorkspace({
  accounts,
  onCreateAccount,
  onRenameAccount,
  onRecordBalance,
  onArchiveAccount,
  initialFilter = "active",
  defaultBalanceDate = "",
}: ManualAccountsWorkspaceProps) {
  const [filter, setFilter] = useState<AccountListFilter>(initialFilter);
  const [workspaceStatus, setWorkspaceStatus] = useState<string | null>(null);
  const [focusActiveSeq, setFocusActiveSeq] = useState(0);
  const activeFilterRef = useRef<HTMLButtonElement>(null);
  const filterRef = useRef<AccountListFilter>(filter);

  useEffect(() => {
    filterRef.current = filter;
  }, [filter]);

  useEffect(() => {
    if (focusActiveSeq === 0) return;
    // Focus a surviving control after React removes the archived card from the Active list.
    activeFilterRef.current?.focus();
  }, [focusActiveSeq]);

  async function handleWorkspaceArchive(
    input: ArchiveManualAccountInput,
  ): Promise<ManualAccountActionResult> {
    if (!onArchiveAccount) {
      return {
        ok: false,
        error: "Archive callback is not connected.",
      };
    }

    const targetAccount = accounts.find(
      (account) => account.id === input.accountId,
    );
    const result = await onArchiveAccount(input);
    if (result.ok) {
      const message =
        result.message ??
        (targetAccount
          ? `${targetAccount.name} archived. History is retained.`
          : "Account archived. History is retained.");
      setWorkspaceStatus(message);
      if (filterRef.current === "active") {
        setFocusActiveSeq((prev) => prev + 1);
      }
    }
    return result;
  }

  const activeCount = accounts.filter((a) => a.archivedAt === null).length;
  const archivedCount = accounts.length - activeCount;

  const visibleAccounts = accounts.filter((account) => {
    if (filter === "active") return account.archivedAt === null;
    if (filter === "archived") return account.archivedAt !== null;
    return true;
  });

  const filterOptions: {
    id: AccountListFilter;
    label: string;
    count: number;
  }[] = [
    { id: "active", label: "Active", count: activeCount },
    { id: "all", label: "All", count: accounts.length },
    { id: "archived", label: "Archived", count: archivedCount },
  ];

  return (
    <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(330px,410px)_1fr] lg:items-start">
      <div className="lg:sticky lg:top-6">
        <CreateManualAccountForm onCreateAccount={onCreateAccount} />
      </div>

      <section aria-labelledby="accounts-list-heading" className="min-w-0">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h2
              id="accounts-list-heading"
              className="font-serif text-2xl tracking-tight text-[#163e34] sm:text-3xl"
            >
              Accounts
            </h2>
            <p className="mt-1 text-xs leading-5 text-[#496359]">
              Preview only · Sign rules and totals belong to the domain layer.
            </p>
          </div>

          <div
            role="group"
            aria-label="Filter accounts by status"
            className="inline-flex flex-wrap gap-1.5 rounded-full border border-[#163e34]/12 bg-white p-1"
          >
            {filterOptions.map((option) => {
              const selected = filter === option.id;
              return (
                <button
                  key={option.id}
                  ref={option.id === "active" ? activeFilterRef : undefined}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => setFilter(option.id)}
                  className={`min-h-9 cursor-pointer rounded-full px-3.5 py-1 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#163e34] ${
                    selected
                      ? "bg-[#163e34] text-[#fafaf7]"
                      : "text-[#38544b] hover:bg-[#e6eee4]"
                  }`}
                >
                  {option.label}{" "}
                  <span
                    className={`tabular-nums ${
                      selected ? "text-[#e6eee4]" : "text-[#496359]"
                    }`}
                  >
                    ({option.count})
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        <div
          role="status"
          aria-live="polite"
          aria-atomic="true"
          className={
            workspaceStatus
              ? "mt-4 flex items-start gap-2.5 rounded-2xl border border-[#346957]/30 bg-white px-4 py-3 text-sm text-[#163e34]"
              : "sr-only"
          }
        >
          {workspaceStatus ? (
            <>
              <CheckCircle2
                size={17}
                className="mt-0.5 shrink-0 text-[#346957]"
                aria-hidden
              />
              <span>{workspaceStatus}</span>
            </>
          ) : null}
        </div>

        {visibleAccounts.length === 0 ? (
          <div className="mt-5 rounded-3xl border border-dashed border-[#163e34]/20 bg-white p-8 text-center">
            <h3 className="font-serif text-2xl text-[#163e34]">
              No {filter === "all" ? "" : `${filter} `}accounts
            </h3>
            <p className="mt-2 text-sm text-[#496359]">
              {filter === "archived"
                ? "Archived accounts will appear here with their dated history retained."
                : "Add a manual asset or debt using the form to preview it here."}
            </p>
          </div>
        ) : (
          <div className="mt-5 space-y-4">
            {visibleAccounts.map((account) => (
              <ManualAccountItem
                key={account.id}
                account={account}
                onRenameAccount={onRenameAccount}
                onRecordBalance={onRecordBalance}
                onArchiveAccount={
                  onArchiveAccount ? handleWorkspaceArchive : undefined
                }
                defaultBalanceDate={defaultBalanceDate}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
