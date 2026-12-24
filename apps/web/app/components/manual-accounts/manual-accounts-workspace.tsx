"use client";

import { useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Landmark } from "lucide-react";
import { EmptyState } from "../shell/page-parts";
import { CreateManualAccountForm } from "./create-manual-account-form";
import { ManualAccountItem } from "./manual-account-item";
import type {
  ArchiveManualAccountInput,
  RenameManualAccountInput,
  RecordDatedBalanceInput,
  ManualAccountActionResult,
  ManualAccountCallbacks,
  ManualAccountRecord,
} from "./manual-accounts.types";

type AccountListFilter = "active" | "all" | "archived";

interface ManualAccountsWorkspaceProps extends ManualAccountCallbacks {
  accounts: readonly ManualAccountRecord[];
  onRetryHistory?: (id: string) => Promise<void>;
}

type WorkspaceAction = "rename" | "balance" | "archive";

interface HiddenFailureNotice {
  accountId: string;
  action: WorkspaceAction;
  message: string;
}

const ACTION_LABELS: Record<WorkspaceAction, string> = {
  rename: "rename",
  balance: "balance update",
  archive: "archive",
};

export function ManualAccountsWorkspace({
  accounts,
  onCreateAccount,
  onRenameAccount,
  onRecordBalance,
  onArchiveAccount,
  onRetryHistory,
}: ManualAccountsWorkspaceProps) {
  const [filter, setFilter] = useState<AccountListFilter>("active");
  const [workspaceStatus, setWorkspaceStatus] = useState<string | null>(null);
  const [hiddenFailures, setHiddenFailures] = useState<
    Record<string, HiddenFailureNotice>
  >({});
  const [focusActiveSeq, setFocusActiveSeq] = useState(0);
  const activeFilterRef = useRef<HTMLButtonElement>(null);
  const filterRef = useRef<AccountListFilter>(filter);
  const accountsRef = useRef(accounts);
  const isMountedRef = useRef(true);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    filterRef.current = filter;
  }, [filter]);

  useEffect(() => {
    accountsRef.current = accounts;
  }, [accounts]);

  useEffect(() => {
    if (focusActiveSeq === 0) return;
    // Focus a surviving control after React removes the archived card from the Active list.
    activeFilterRef.current?.focus();
  }, [focusActiveSeq]);

  function clearHiddenFailure(accountId: string, action: WorkspaceAction) {
    const key = `${accountId}:${action}`;
    setHiddenFailures((prev) => {
      if (!(key in prev)) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  }

  function clearAccountHiddenFailures(accountId: string) {
    setHiddenFailures((prev) => {
      let changed = false;
      const next: Record<string, HiddenFailureNotice> = {};
      for (const [key, notice] of Object.entries(prev)) {
        if (notice.accountId === accountId) {
          changed = true;
        } else {
          next[key] = notice;
        }
      }
      return changed ? next : prev;
    });
  }

  function recordIfHiddenFailure(
    accountId: string,
    action: WorkspaceAction,
    result: ManualAccountActionResult,
  ) {
    if (result.ok) {
      clearHiddenFailure(accountId, action);
      return;
    }
    const targetAccount = accountsRef.current.find((a) => a.id === accountId);
    if (!targetAccount) return;
    const currentFilter = filterRef.current;
    const isHidden =
      (currentFilter === "active" && targetAccount.archivedAt !== null) ||
      (currentFilter === "archived" && targetAccount.archivedAt === null);
    if (isHidden) {
      const targetView =
        targetAccount.archivedAt === null ? "Active" : "Archived";
      const key = `${accountId}:${action}`;
      setHiddenFailures((prev) => ({
        ...prev,
        [key]: {
          accountId,
          action,
          message: `The ${ACTION_LABELS[action]} for ${targetAccount.name} needs attention. Switch to ${targetView} to review and retry.`,
        },
      }));
    }
  }

  async function handleWorkspaceRename(
    input: RenameManualAccountInput,
  ): Promise<ManualAccountActionResult> {
    const result = await onRenameAccount(input);
    if (!isMountedRef.current) return result;
    recordIfHiddenFailure(input.accountId, "rename", result);
    return result;
  }

  async function handleWorkspaceRecordBalance(
    input: RecordDatedBalanceInput,
  ): Promise<ManualAccountActionResult> {
    const result = await onRecordBalance(input);
    if (!isMountedRef.current) return result;
    recordIfHiddenFailure(input.accountId, "balance", result);
    return result;
  }

  async function handleWorkspaceArchive(
    input: ArchiveManualAccountInput,
  ): Promise<ManualAccountActionResult> {
    const result = await onArchiveAccount(input);
    if (!isMountedRef.current) return result;
    if (result.ok) {
      clearAccountHiddenFailures(input.accountId);
      setWorkspaceStatus(result.message);
      if (filterRef.current === "active") {
        setFocusActiveSeq((prev) => prev + 1);
      }
    } else {
      recordIfHiddenFailure(input.accountId, "archive", result);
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

  const hiddenFailureList = Object.values(hiddenFailures).filter((notice) => {
    const account = accounts.find((a) => a.id === notice.accountId);
    return account !== undefined && account.archivedAt === null;
  });

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_42%] lg:items-start">
      <section aria-labelledby="accounts-list-heading" className="min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex w-full flex-wrap items-center justify-between gap-2 lg:w-auto">
            <h2
              id="accounts-list-heading"
              className="font-semibold text-2xl tracking-tight text-ink sm:text-3xl"
            >
              Your accounts
            </h2>
            {accounts.length > 0 && (
              <a
                href="#add-account"
                className="inline-flex min-h-11 items-center text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 lg:hidden"
                onClick={(event) => {
                  const form = document.getElementById("add-account");
                  if (!form) return;
                  event.preventDefault();
                  form.scrollIntoView();
                  form
                    .querySelector<HTMLInputElement>(
                      'input[type="radio"]:checked',
                    )
                    ?.focus({ preventScroll: true });
                }}
              >
                Add account
              </a>
            )}
          </div>

          <div
            role="group"
            aria-label="Filter accounts by status"
            className="inline-flex flex-wrap gap-1.5 rounded-full border border-ink/12 bg-white p-1"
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
                  className={`min-h-11 cursor-pointer rounded-full px-3.5 py-1 text-xs font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${
                    selected
                      ? "bg-action text-ivory"
                      : "text-muted hover:bg-soft"
                  }`}
                >
                  {selected && <span aria-hidden>✓ </span>}
                  {option.label}{" "}
                  <span
                    className={`tabular-nums ${
                      selected ? "text-ivory" : "text-muted"
                    }`}
                  >
                    ({option.count})
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {hiddenFailureList.length > 0 ? (
          <div
            role="alert"
            className="mt-4 wrap-anywhere space-y-2 rounded-2xl border border-error bg-danger px-4 py-3 text-sm text-error"
          >
            {hiddenFailureList.map((notice) => (
              <div
                key={`${notice.accountId}:${notice.action}`}
                className="flex items-start gap-2.5"
              >
                <AlertCircle
                  size={17}
                  className="mt-0.5 shrink-0 text-error"
                  aria-hidden
                />
                <span>{notice.message}</span>
              </div>
            ))}
          </div>
        ) : null}

        <div
          role="status"
          aria-live="polite"
          aria-atomic="true"
          className={
            workspaceStatus
              ? "mt-4 wrap-anywhere flex items-start gap-2.5 rounded-2xl border border-action bg-white px-4 py-3 text-sm text-ink"
              : "sr-only"
          }
        >
          {workspaceStatus ? (
            <>
              <CheckCircle2
                size={17}
                className="mt-0.5 shrink-0 text-action"
                aria-hidden
              />
              <span>{workspaceStatus}</span>
            </>
          ) : null}
        </div>

        {visibleAccounts.length === 0 ? (
          <div className="mt-5">
            <EmptyState
              icon={Landmark}
              title={`No ${filter === "all" ? "" : filter + " "}accounts`}
            >
              {filter === "archived"
                ? "Archived accounts and their balance history will appear here."
                : "Add a manual account to start tracking balances."}
            </EmptyState>
          </div>
        ) : null}

        {/* Keep cards mounted across filter changes so pending saves, drafts, and errors survive. */}
        <div
          className={visibleAccounts.length === 0 ? "hidden" : "mt-5 space-y-4"}
        >
          {accounts.map((account) => {
            const isVisible =
              filter === "all" ||
              (filter === "active"
                ? account.archivedAt === null
                : account.archivedAt !== null);
            return (
              <div key={account.id} hidden={!isVisible}>
                <ManualAccountItem
                  account={account}
                  onRenameAccount={handleWorkspaceRename}
                  onRecordBalance={handleWorkspaceRecordBalance}
                  onArchiveAccount={handleWorkspaceArchive}
                  onCancelPanel={(panel) =>
                    clearHiddenFailure(account.id, panel)
                  }
                  onRetryHistory={onRetryHistory}
                />
              </div>
            );
          })}
        </div>
      </section>
      <CreateManualAccountForm onCreateAccount={onCreateAccount} />
    </div>
  );
}
