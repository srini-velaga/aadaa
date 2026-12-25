import type { OverviewSource } from "../../components/overview/reports";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { handOver } from "../transactions/handover";
import { answerTransfer, inTurn } from "../transactions/private";
import { readLatest } from "../transactions/read-page";

/** Reads the signed-in owner's reports from the browser. */
export function privateSource(session: Session): OverviewSource {
  return {
    answerTransfer: inTurn()(answerTransfer(session)),
    openTransactions: (filters) => handOver(session, filters),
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
    loadLatest: () =>
      readLatest((query) =>
        session.call((api, options) =>
          api.GET("/v1/transactions", { ...options, params: { query } }),
        ),
      ),
  };
}
