import type { Period } from "../cash-flow-view/model";
import type { AccountNames } from "../overview/coverage";

const PAYS = new Set(["checking", "credit_card", "cash"]);

/** Undefined while the account isn't known. */
export function pays(id: string, accounts: AccountNames) {
  const kind = accounts?.find((account) => account.id === id)?.kind;
  return kind && PAYS.has(kind);
}

/** Without accounts that only bring interest or have a value, which spend nothing. */
export const spendingOf = (p: Period, accounts: AccountNames): Period => ({
  ...p,
  late: p.late?.filter(
    ({ account_id }) => pays(account_id, accounts) !== false,
  ),
});
