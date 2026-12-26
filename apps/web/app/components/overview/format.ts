import {
  formatExactAmount,
  roundAmount,
  UNAVAILABLE,
} from "../charts/charts-format";
import { amountDirection } from "../transactions/transactions.format";

/** With every digit, for a single row that must match its source. */
export const exactMoney = (amount: string | null, currency = "USD") =>
  formatExactAmount(amount, currency, "en-US") ?? UNAVAILABLE;

/** In whole cents, because one brokerage account with more digits adds them to every total. */
export const money = (amount: string | null, currency = "USD") =>
  exactMoney(amount && roundAmount(amount, currency), currency);

export function signed(value: string, label = value) {
  const direction = amountDirection(value);
  if (direction === "none") return label.replace(/^-/, "");
  return direction === "in" ? "+" + label : label;
}
