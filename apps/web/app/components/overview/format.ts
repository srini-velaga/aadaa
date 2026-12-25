import { formatExactAmount, UNAVAILABLE } from "../charts/charts-format";
import { amountDirection } from "../transactions/transactions.format";

export const money = (amount: string | null, currency = "USD") =>
  formatExactAmount(amount, currency, "en-US") ?? UNAVAILABLE;

export function signed(value: string, label = value) {
  const direction = amountDirection(value);
  if (direction === "none") return label.replace(/^-/, "");
  return direction === "in" ? "+" + label : label;
}
