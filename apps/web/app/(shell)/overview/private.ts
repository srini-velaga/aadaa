import type { OverviewSource } from "../../components/overview/reports";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { readLatest } from "../transactions/read-page";

/** Reads the signed-in owner's reports from the browser. */
export function privateSource(session: Session): OverviewSource {
  return {
    loadOverview: () =>
      readPrivate(session, (api, options) => api.GET("/v1/overview", options)),
    loadCashFlow: () =>
      readPrivate(session, (api, options) => api.GET("/v1/cash-flow", options)),
    loadAccounts: () =>
      readPrivate(session, (api, options) => api.GET("/v1/accounts", options)),
    loadLatest: () =>
      readLatest((query) =>
        session.call((api, options) =>
          api.GET("/v1/transactions", { ...options, params: { query } }),
        ),
      ),
  };
}
