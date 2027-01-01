"use client";

import { ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Feedback } from "../feedback";
import { TILE_CLASS } from "../transactions/transactions.styles";
import { CreateManualAccountForm } from "./create-manual-account-form";
import { ManualAccountItem } from "./manual-account-item";
import type {
  ArchiveManualAccountInput,
  ManualAccountCallbacks,
  ManualAccountRecord,
} from "./manual-accounts.types";

type Actions = Omit<ManualAccountCallbacks, "onCreateAccount"> & {
  onRetryHistory?: (id: string) => Promise<void>;
  canImport?: boolean;
};

function count(accounts: readonly ManualAccountRecord[]) {
  return `${accounts.length} ${accounts.length === 1 ? "account" : "accounts"}`;
}

function AccountsTile({
  name,
  aside,
  toggle,
  children,
}: {
  name: string;
  aside: string;
  /** Makes the title a button that shows and hides the rest. */
  toggle?: { open: boolean; onToggle: () => void };
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className={`${TILE_CLASS} min-w-0 wrap-anywhere`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 id={id} className="text-xl font-bold tracking-tight">
          {toggle ? (
            <button
              type="button"
              aria-expanded={toggle.open}
              onClick={toggle.onToggle}
              className="-my-2 inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-lg text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            >
              {name}
              <ChevronDown
                size={20}
                aria-hidden
                className={toggle.open ? "rotate-180" : ""}
              />
            </button>
          ) : (
            name
          )}
        </h2>
        <p className="text-sm text-muted">{aside}</p>
      </div>
      {children}
    </section>
  );
}

/**
 * Tells what archiving or restoring did, because the account moves away with its own
 * message, and what else happened to the accounts below. An archive can be undone here,
 * and later under “Archived accounts”.
 */
export function useArchiving({
  onArchiveAccount,
  onRestoreAccount,
}: Pick<ManualAccountCallbacks, "onArchiveAccount" | "onRestoreAccount">) {
  const [told, setTold] = useState<{
    message: string;
    /** What was archived, if that can be undone. */
    archived?: ArchiveManualAccountInput;
    problem?: string;
  } | null>(null);
  const [undoing, setUndoing] = useState(false);
  const ref = useRef<HTMLParagraphElement>(null);
  const message = told?.message;
  useEffect(() => {
    if (message) ref.current?.focus();
  }, [message]);
  const say = (message: string | null) => setTold(message ? { message } : null);
  async function archive(input: ArchiveManualAccountInput) {
    setTold(null);
    const result = await onArchiveAccount(input);
    if (result.ok)
      setTold({
        message: result.message,
        archived: onRestoreAccount && input,
      });
    return result;
  }
  async function restore(input: ArchiveManualAccountInput) {
    setTold(null);
    const result = await onRestoreAccount!(input);
    if (result.ok) say(result.message);
    return result;
  }
  async function undo(input: ArchiveManualAccountInput) {
    setUndoing(true);
    const failed = (problem: string) =>
      setTold((last) => last && { ...last, problem });
    try {
      const result = await onRestoreAccount!(input);
      if (result.ok) say(result.message);
      else failed(result.error);
    } catch {
      failed("We could not confirm that it is back. Undo it again to be sure.");
    } finally {
      setUndoing(false);
    }
  }
  const archived = told?.archived;
  return {
    status: (
      <Feedback
        ref={ref}
        busy={undoing}
        problem={told?.problem}
        onUndo={archived && (() => void undo(archived))}
        onDismiss={() => {
          // The buttons go away, and the place of the words stays.
          ref.current?.focus();
          setTold(null);
        }}
      >
        {message}
      </Feedback>
    ),
    say,
    archive,
    restore: onRestoreAccount && restore,
  };
}

/** The accounts that the owner keeps, those without a bank tile, and archived ones. */
export function AccountLists({
  accounts,
  fromBanks = [],
  ...actions
}: Actions & {
  /** Without the bank accounts that are on screen elsewhere. */
  accounts: readonly ManualAccountRecord[];
  /** Bank accounts whose bank is not on screen. */
  fromBanks?: readonly ManualAccountRecord[];
}) {
  const [open, setOpen] = useState(false);
  const active = accounts.filter(({ archivedAt }) => archivedAt === null);
  const archived = accounts.filter(({ archivedAt }) => archivedAt !== null);
  const list = (rows: readonly ManualAccountRecord[]) => (
    <div className="mt-1 -mb-4 divide-y divide-ink/10">
      {rows.map((account) => (
        <ManualAccountItem key={account.id} account={account} {...actions} />
      ))}
    </div>
  );
  return (
    <>
      {fromBanks.length > 0 && (
        <AccountsTile name="Accounts from your banks" aside={count(fromBanks)}>
          {list(fromBanks)}
        </AccountsTile>
      )}
      {active.length > 0 && (
        <AccountsTile name="Accounts you keep by hand" aside={count(active)}>
          {list(active)}
        </AccountsTile>
      )}
      {archived.length > 0 && (
        <AccountsTile
          name="Archived accounts"
          aside={count(archived)}
          toggle={{ open, onToggle: () => setOpen(!open) }}
        >
          {open && list(archived)}
        </AccountsTile>
      )}
    </>
  );
}

/** The accounts kept by hand, with the form below them. */
export function ManualAccountsWorkspace({
  accounts,
  onCreateAccount,
  onArchiveAccount,
  onRestoreAccount,
  ...actions
}: ManualAccountCallbacks & { accounts: readonly ManualAccountRecord[] }) {
  const { status, archive, restore } = useArchiving({
    onArchiveAccount,
    onRestoreAccount,
  });
  return (
    <div className="relative grid grid-cols-1 gap-4">
      {status}
      <AccountLists
        accounts={accounts}
        onArchiveAccount={archive}
        onRestoreAccount={restore}
        {...actions}
      />
      <CreateManualAccountForm onCreateAccount={onCreateAccount} />
    </div>
  );
}
