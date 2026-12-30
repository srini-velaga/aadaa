import { loadHoldings } from "../../investments";
import { loadAccounts } from "../../accounts";
import {
  loadAhead,
  loadAheadMonth,
  loadOverview,
  loadAlerts,
  loadCashFlow,
  loadBreakdown,
  loadPace,
  loadRecaps,
  loadVendors,
  loadMerchants,
} from "../../overview";

export function demoReports() {
  const source = {
    loadHoldings,
    loadAccounts,
    loadAhead,
    loadAheadMonth,
    loadOverview,
    loadAlerts,
    loadCashFlow,
    loadBreakdown,
    loadPace,
    loadRecaps,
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
