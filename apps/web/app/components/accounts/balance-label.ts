import { UNAVAILABLE } from "../charts/charts-format";
import { getAccountTypeOptions } from "../manual-accounts/manual-accounts.validation";
import type {
  ManualAccountType,
  ManualBalanceSnapshot,
} from "../manual-accounts/manual-accounts.types";
import { money } from "../overview/format";
import { amountDirection } from "../transactions/transactions.format";

const debts = getAccountTypeOptions("debt");

export function isDebt(kind: ManualAccountType) {
  return debts.some(({ value }) => value === kind);
}

/** Pass `exactMoney` where somebody checks what they typed. */
export function balanceLabel(
  kind: ManualAccountType,
  balance: Pick<ManualBalanceSnapshot, "amount" | "currency"> | null,
  format = money,
) {
  if (!balance || balance.amount === null) return UNAVAILABLE;
  const { amount, currency } = balance;
  const debt = isDebt(kind);
  const label = format(debt ? amount.replace(/^-/, "") : amount, currency);
  if (label === UNAVAILABLE) return label;
  if (debt) {
    const direction = amountDirection(amount);
    if (direction === "in") return label + " owed";
    if (direction === "out") return label + " credit in your favor";
  }
  return label;
}
