import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";

// Shared with Overview. Bank notices stay in the lazy signed-in Investments view.
export function readHoldings(session: Session, id: string) {
  return readPrivate(session, (api, options) =>
    api.GET("/v1/accounts/{account_id}/holdings", {
      ...options,
      params: { path: { account_id: id } },
    }),
  );
}

export function readPortfolio(session: Session) {
  return readPrivate(session, (api, options) =>
    api.GET("/v1/portfolio", options),
  );
}
