import type { ManualAccountRecord } from "../../components/manual-accounts/manual-accounts.types";

/**
 * Adds and updates the accounts that a bank keeps. Manual ones stay as they are on
 * screen, because a change to them may have been saved since `found` was read.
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
    ...rows.map((row) => (row.archivedAt ? row : (fresh.get(row.id) ?? row))),
  ];
}
