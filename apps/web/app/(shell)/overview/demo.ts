import { loadAccounts } from "../../accounts";
import { loadRecent } from "../../transactions";
import {
  loadAhead,
  loadAheadMonth,
  loadOverview,
  loadAlerts,
  loadCashFlow,
  loadBreakdown,
  loadPace,
  loadRecaps,
  loadRecurring,
  loadVendors,
  loadMerchants,
} from "../../overview";

export function demoReports() {
  const source = {
    loadAccounts,
    loadRecent,
    loadAhead,
    loadAheadMonth,
    loadOverview,
    loadAlerts,
    loadCashFlow,
    loadBreakdown,
    loadPace,
    loadRecaps,
    loadRecurring,
    loadVendors,
    loadMerchants,
  };
  return {
    source,
    alerts: loadAlerts(),
    flow: loadCashFlow(),
    accounts: loadAccounts(),
  };
}
