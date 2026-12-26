import type { components } from "@finance/api-client";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  FailedScene,
  LoadingAccounts,
  LoadingTotals,
} from "../../components/accounts/accounts";
import { AccountsScene } from "../../components/accounts/accounts-scene";
import { isDebt } from "../../components/accounts/balance-label";
import type { TotalsAccount } from "../../components/accounts/totals";
import { SCENE_NOTE_CLASS } from "../../components/fields/scene-note";
import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";
import { coverageText } from "../../components/overview/coverage";
import { Retry } from "../../components/report";
import { waitingForBank } from "./with-bank-accounts";

type Overview = components["schemas"]["Overview"];
type Accounts = readonly ManualAccountRecord[];

export function toTotals({
  id,
  name,
  accountType,
  archivedAt,
  currentBalance,
}: ManualAccountRecord): TotalsAccount {
  return {
    id,
    name,
    kind: accountType,
    archived_at: archivedAt,
    balance: currentBalance && {
      amount: currentBalance.amount,
      currency: currentBalance.currency as "USD",
      as_of: currentBalance.asOfDate,
    },
  };
}

/**
 * The overview, read again after every change to the accounts. Until it is back, what is
 * shown goes with the accounts from before, because the two only add up together.
 */
export function useTotals(
  load: () => Promise<Overview | null>,
  /** Undefined until they have loaded, and null if they could not be. */
  accounts: Accounts | null | undefined,
) {
  const [shown, setShown] = useState<{
    accounts: Accounts;
    report: Overview | null;
  }>();
  const [attempt, setAttempt] = useState(0);
  // The first read does not wait for the accounts.
  const first = useRef<Promise<Overview | null>>(undefined);
  useEffect(() => {
    first.current = load();
  }, [load]);
  useEffect(() => {
    if (!accounts) {
      // By the time they can be read again, the first answer may be old or a failure.
      if (accounts === null) first.current = undefined;
      return;
    }
    let current = true;
    const request = first.current ?? load();
    first.current = undefined;
    void request.then((report) => {
      if (current) setShown({ accounts, report });
    });
    return () => {
      current = false;
    };
  }, [accounts, load, attempt]);
  return {
    shown,
    retry: useCallback(() => {
      setShown(undefined);
      setAttempt((n) => n + 1);
    }, []),
  };
}

const isOpen = (row: ManualAccountRecord) => row.archivedAt === null;

/** What the owner has and owes, above their banks. */
export function SignedInTotals({
  accounts,
  totals: { shown, retry },
}: {
  accounts: Accounts | undefined;
  totals: ReturnType<typeof useTotals>;
}) {
  if (!accounts) return <LoadingAccounts />;
  const open = accounts.filter(isOpen);
  // Nothing to draw. The page says below how to begin.
  if (open.length === 0) return null;
  // What was read before the first account says nothing about it.
  if (!shown?.accounts.some(isOpen))
    return (
      <LoadingTotals owes={open.some((row) => isDebt(row.accountType))}>
        <p className={SCENE_NOTE_CLASS.below + " min-h-lh"} />
      </LoadingTotals>
    );
  if (!shown.report)
    return (
      <FailedScene>
        <Retry name="Totals" retry={retry} />
      </FailedScene>
    );
  // An archived account can still count, instead of the one that takes over from it.
  const waiting = waitingForBank(shown.accounts);
  const later = new Set(waiting.values());
  return (
    <>
      <AccountsScene
        accounts={shown.accounts
          .filter(({ id }) => !later.has(id))
          .map((row) =>
            toTotals(waiting.has(row.id) ? { ...row, archivedAt: null } : row),
          )}
        report={shown.report}
      />
      <p className={SCENE_NOTE_CLASS.below}>{coverageText(shown.report)}</p>
    </>
  );
}
