import type { AlertList } from "../../components/overview/alert-model";
import { own } from "../cash-flow/fixtures";

export const bank = {
  kind: "bank_sign_in",
  id: "bank",
  connection_id: "synthetic",
  institution_name: "Chase",
  read: false,
} as const;
export const above = {
  kind: "above_usual",
  id: "above",
  category: "dining",
  period: "2025-12",
  spent: "130",
  usual: "49.85",
  over: "80.15",
  read: false,
} as const;
export const reached = {
  ...above,
  kind: "usual_reached",
  id: "reached",
  category: "groceries",
  spent: "250",
  usual: "250",
  over: "0",
} as const;
export const pay = {
  kind: "paycheck",
  id: "pay",
  transaction_id: "synthetic",
  source: "Payroll",
  period: "2025-11",
  posted_on: "2025-11-28",
  amount: "2600",
  read: false,
} as const;
export function fixture(name: string): AlertList {
  const list: AlertList = {
    as_of: "2025-12-01T00:00:00Z",
    currency: "USD",
    alerts: [bank, above, reached, pay],
  };
  switch (name) {
    case "one":
      list.alerts = [pay];
      break;
    case "none":
      list.alerts = [];
      break;
    case "read":
    case "fail-reset":
      list.alerts = list.alerts.map((a) => ({ ...a, read: true }));
      break;
    case "unknown":
      list.alerts = [{ ...above, kind: "future" } as never, pay];
      break;
    case "long":
      list.alerts = [
        {
          ...bank,
          institution_name:
            "The very long synthetic name of a financial institution",
        },
        { ...above, category: own.id },
      ];
      break;
    case "fail-save":
      list.alerts = [pay];
      break;
    case "slow":
      list.alerts = [above, reached, pay];
      break;
  }
  return list;
}
