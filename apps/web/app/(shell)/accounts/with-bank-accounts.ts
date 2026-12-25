import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";

/**
 * Adds, updates and removes the accounts that a bank keeps. Manual ones stay as they are
 * on screen, because a change to them may have been saved since `found` was read.
 */
export function withBankAccounts(
  rows: readonly ManualAccountRecord[],
  found: readonly ManualAccountRecord[],
): ManualAccountRecord[] {
  const known = new Set(rows.map((row) => row.id));
  const fresh = new Map(
    found.filter((row) => row.readOnly).map((row) => [row.id, row]),
  );
  return [
    ...[...fresh.values()].filter((row) => !known.has(row.id)),
    // Archiving can't be undone, so a read that does not know of it is older.
    ...rows
      // One is gone when the owner has said that it was another one all along.
      .filter((row) => !row.readOnly || fresh.has(row.id))
      .map((row) => {
        const now = fresh.get(row.id);
        if (row.archivedAt || !now) return row;
        if (!now.historyFailed) return now;
        // The last known balance shows its date, so it says more than none.
        return {
          ...now,
          currentBalance: now.currentBalance ?? row.currentBalance,
          balanceHistory: row.balanceHistory,
        };
      }),
  ];
}
