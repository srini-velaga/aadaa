import { loadHistory } from "../accounts/history";
import { rewardsSource } from "../accounts/rewards";
import { readHoldings } from "../investments/holdings";
import { ownCategorySource, withNames } from "../transactions/own-categories";
import type { AlertList } from "../../components/overview/alert-model";
import { handOverBank, payment, quarter } from "../accounts/handover";
import { firstMonth, thisMonth, YEAR } from "../../components/overview/period";
import type { OverviewSource } from "../../components/overview/reports";
import { orNoMerchants } from "../../components/spending/merchants-answer";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { handOver } from "../transactions/handover";
import { inTurn } from "../transactions/private";
import { watchSource } from "../trends/watches";
import { together } from "../../components/overview/payments";
import { cashAheadSource } from "../trends/cash-ahead";
import { goalSource } from "../trends/goals";
import { monthlyPlanSource } from "../trends/monthly-plan";
import { paydaySource } from "../trends/paydays";
import { sendToForecast } from "../../components/cash-flow-view/return";
import { loadRecurring } from "./recurring/private";

/** Reads the signed-in owner's reports from the browser. */
export function privateSource(session: Session): OverviewSource {
  // A queued read or reset can start after a different owner signs in.
  const owner = session.getSnapshot().sessionId;
  const current = () => owner && owner === session.getSnapshot().sessionId;
  const next = inTurn()((ask: () => Promise<AlertList | null>) =>
    current() ? ask() : Promise.resolve(null),
  );
  return {
    sessionId: owner,
    rewards: rewardsSource(session),
    paydays: paydaySource(session),
    cashAhead: cashAheadSource(session),
    goals: goalSource(session),
    monthlyPlan: monthlyPlanSource(session),
    openCashAhead: (id) => sendToForecast({ sessionId: owner }, id),
    loadHistory: (id) =>
      current() ? loadHistory(session, id) : Promise.resolve(null),
    loadHoldings: (id) =>
      current() ? readHoldings(session, id) : Promise.resolve(null),
    openQuarter: (value) => {
      if (current()) quarter.send(session, value);
    },
    openBank: (id) => handOverBank(session, id),
    loadAlerts: () =>
      next(() =>
        readPrivate(session, (api, options) => api.GET("/v1/alerts", options)),
      ),
    readAlert: (id) =>
      next(() =>
        readPrivate(session, (api, options) =>
          api.POST("/v1/alerts/read", {
            ...options,
            body: { id },
            keepalive: true,
          }),
        ),
      ),
    bringAlertsBack: () =>
      next(() =>
        readPrivate(session, (api, options) =>
          api.POST("/v1/alerts/reset", options),
        ),
      ),
    openTransactions: (filters) => handOver(session, filters),
    watches: watchSource(session),
    loadBreakdown: (interval) =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/cash-flow/breakdown", {
          ...options,
          params: { query: { interval } },
        }),
      ),
    loadPace: () =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/cash-flow/pace", options),
      ),
    loadRecaps: () =>
      readPrivate(session, (api, options) => api.GET("/v1/recaps", options)),
    loadVendors: (period, category) =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/cash-flow/vendors", {
          ...options,
          params: { query: { period, category } },
        }),
      ),
    loadMerchants: (period) =>
      readPrivate(session, (api, options) =>
        orNoMerchants(
          period,
          api.GET("/v1/cash-flow/merchants", {
            ...options,
            params: { query: { period } },
          }),
        ),
      ),
    loadOverview: (range) =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/overview", { ...options, params: { query: range } }),
      ),
    loadCashFlow: (range) =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/cash-flow", { ...options, params: { query: range } }),
      ),
    loadAccounts: () =>
      readPrivate(session, (api, options) => api.GET("/v1/accounts", options)),
    openPayment: (id) => payment.send(session, id),
    loadAheadMonth: (month) =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/looking-ahead/months/{month}", {
          ...options,
          params: { path: { month } },
        }),
      ),
    loadAhead: () =>
      together(
        readPrivate(session, (api, options) =>
          api.GET("/v1/looking-ahead", options),
        ),
        loadRecurring(session),
      ),
  };
}

/**
 * The same months as cash flow, which ends with the latest transaction. That is nearly
 * always this month, and otherwise the reports ask again.
 */
export async function loadYear({
  loadOverview,
}: Pick<ReturnType<typeof privateSource>, "loadOverview">) {
  const start = firstMonth(YEAR, thisMonth()) + "-01";
  const report = await loadOverview({ start });
  // Where every balance is older, the API answers for the first day of the range. Only
  // without a range does it end with the latest balance.
  return report?.day === start ? loadOverview() : report;
}

export function loadReports(session: Session) {
  const source = privateSource(session);
  const own = ownCategorySource(session);
  const initial = own.list();
  return {
    own: { source: own, initial },
    reports: {
      source,
      alerts: withNames(source.loadAlerts(), initial),
      flow: withNames(source.loadCashFlow(), initial),
      accounts: source.loadAccounts(),
    },
  };
}
