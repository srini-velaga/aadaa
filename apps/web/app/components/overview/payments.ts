import type { components } from "@finance/api-client";
import { exactMoney } from "./format";
type Schema = components["schemas"];
export type Recurring = Schema["RecurringPayments"];
export type Payment = Schema["RecurringItem"];
export type Ahead = Schema["Ahead"];
export const recurringPath = "/overview/recurring";
export type OpenPayment = (id: string) => void;
export function paymentLink(id: string, open?: OpenPayment) {
  return open
    ? { href: recurringPath, onNavigate: () => open(id) }
    : { href: recurringPath + "?payment=" + encodeURIComponent(id) };
}
export const merchant = (name: string) => name || "Unknown merchant";
export const price = (amount: string) =>
  exactMoney(amount).replace(/\.00$/, "");
