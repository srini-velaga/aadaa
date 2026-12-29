import { loadAccounts } from "../../accounts";
import {
  loadAhead,
  loadAheadMonth,
  loadOverview,
  loadAlerts,
  loadCashFlow,
  loadBreakdown,
  loadVendors,
} from "../../overview";

export function demoReports() {
  const source = {
    loadAccounts,
    loadAhead,
    loadAheadMonth,
    loadOverview,
    loadAlerts,
    loadCashFlow,
    loadBreakdown,
    loadVendors,
  };
  return {
    source,
    alerts: loadAlerts(),
    flow: loadCashFlow(),
    accounts: loadAccounts(),
  };
}
