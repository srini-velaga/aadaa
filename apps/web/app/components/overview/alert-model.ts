import { day, unit } from "../card-rewards/model";
import { merchant, price } from "./payments";
import type { components } from "@finance/api-client";
import { whole, type Categories } from "../cash-flow-view/model";
import {
  categoryLabel,
  amountDirection,
} from "../transactions/transactions.format";

export type AlertList = components["schemas"]["Alerts"];
const kinds = [
  "bank_sign_in",
  "above_usual",
  "usual_reached",
  "paycheck",
  "price_rise",
  "new_quarter",
] as const;
/** One that this page can show. */
export type Alert = Extract<
  AlertList["alerts"][number],
  { kind: (typeof kinds)[number] }
>;

/** Newer kinds are left out, because the API is deployed on its own. */
export function knownAlerts(list: AlertList) {
  return list.alerts.filter((alert): alert is Alert =>
    kinds.some((kind) => kind === alert.kind),
  );
}
export function unread(alerts: Alert[], hidden: readonly string[]) {
  return alerts.filter((a) => !a.read && !hidden.includes(a.id));
}
export function alertText(alert: Alert, categories: Categories) {
  switch (alert.kind) {
    case "new_quarter":
      return (
        "New " +
        alert.rate +
        unit(alert) +
        " categories " +
        day(alert.starts_on)
      );
    case "price_rise":
      return merchant(alert.name) + " went up by " + price(alert.rise);
    case "bank_sign_in":
      return (alert.institution_name || "A bank") + " needs a new sign-in";
    case "paycheck":
      return "Paycheck arrived";
    case "above_usual":
      return (
        categoryLabel(alert.category, categories) +
        " is " +
        whole(alert.over) +
        " above usual"
      );
    case "usual_reached":
      return categoryLabel(alert.category, categories) + " hit its usual month";
  }
}
export function destination(alert: Alert) {
  switch (alert.kind) {
    case "bank_sign_in":
      return { bank: alert.connection_id };
    case "new_quarter":
      return { quarter: alert };
    case "price_rise":
      return { payment: alert.payment_id };
    case "paycheck":
      return { compare: false, period: alert.period };
    default:
      return { compare: true, period: alert.period, category: alert.category };
  }
}
export function usualMonth(
  alerts: Alert[],
  interval: components["schemas"]["Interval"],
  period: string,
  category: string,
) {
  if (interval !== "month") return;
  for (const alert of alerts) {
    if (
      (alert.kind === "above_usual" || alert.kind === "usual_reached") &&
      alert.period === period &&
      alert.category === category &&
      amountDirection(alert.usual) === "in"
    )
      return alert.usual;
  }
}
