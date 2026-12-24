import { formatExactAmount, UNAVAILABLE } from "../charts/charts-format";
import { getAccountTypeOptions } from "../manual-accounts/manual-accounts.validation";
import type {
  ManualAccountType,
  ManualBalanceSnapshot,
} from "../manual-accounts/manual-accounts.types";
import { amountDirection } from "../transactions/transactions.format";

const debts = getAccountTypeOptions("debt");

export function isDebt(kind: ManualAccountType) {
  return debts.some(({ value }) => value === kind);
}

export function balanceLabel(
  kind: ManualAccountType,
  balance: Pick<ManualBalanceSnapshot, "amount" | "currency"> | null,
) {
  if (!balance || balance.amount === null) return UNAVAILABLE;
  const { amount, currency } = balance;
  const debt = isDebt(kind);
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
