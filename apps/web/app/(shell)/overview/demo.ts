import { loadHoldings } from "../../investments";
import { loadAccounts } from "../../accounts";
import {
  loadAhead,
  loadOverview,
  loadAlerts,
  loadCashFlow,
  loadBreakdown,
  loadVendors,
} from "../../overview";

export function demoReports() {
  const source = {
    loadHoldings,
    loadAccounts,
    loadAhead,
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
