import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";

/**
 * The typed-in accounts that a bank's account takes over from once it has a balance, each
 * with that one. The API counts them until then, although they are archived.
 */
export function waitingForBank(
  rows: readonly ManualAccountRecord[],
): Map<string, string> {
  const byId = new Map(rows.map((row) => [row.id, row]));
  return new Map(
    rows.flatMap(({ id, continuedBy }) => {
      const next = byId.get(continuedBy ?? "");
      const waits =
        next &&
        !next.archivedAt &&
        !next.historyFailed &&
        next.balanceHistory.every(({ amount }) => amount === null);
      return waits ? [[id, next.id] as const] : [];
    }),
  );
}

/**
 * Adds, updates and removes the accounts that a bank keeps. Manual ones stay as they are
 * on screen, because a change to them may have been saved since `found` was read. Only
 * what an answer about a bank's account can change follows it.
 */
export function withBankAccounts(
  rows: readonly ManualAccountRecord[],
  found: readonly ManualAccountRecord[],
): ManualAccountRecord[] {
  const known = new Set(rows.map((row) => row.id));
  const manual = new Map(
    found.filter((row) => !row.readOnly).map((row) => [row.id, row]),
  );
  const fresh = new Map(
    found.filter((row) => row.readOnly).map((row) => [row.id, row]),
  );
  return [
    // One that was typed in elsewhere too, because a question can be about it.
    ...found.filter((row) => !known.has(row.id)),
    ...rows
      // One is gone when the owner has said that it was another one all along.
      .filter((row) => !row.readOnly || fresh.has(row.id))
      .map((row) => {
        const typedIn = manual.get(row.id);
        if (typedIn && !row.readOnly)
          return typedIn.archivedAt === row.archivedAt &&
            typedIn.continuedBy === row.continuedBy
            ? row
            : {
                ...row,
                archivedAt: typedIn.archivedAt,
                continuedBy: typedIn.continuedBy,
              };
        const now = fresh.get(row.id);
        // It is archived and restored on this page, so a read without it is older.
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
