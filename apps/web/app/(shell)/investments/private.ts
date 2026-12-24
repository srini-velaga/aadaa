import type { InvestmentsSource } from "../../components/investments/accounts";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";

/** Reads the signed-in owner's investments from the browser. */
export function privateSource(session: Session): InvestmentsSource {
  const loadHoldings = (id: string) =>
    readPrivate(session, (api, options) =>
      api.GET("/v1/accounts/{account_id}/holdings", {
        ...options,
        params: { path: { account_id: id } },
      }),
    );
  return {
    loadHoldings,
    async loadInvestments() {
      const accounts = await readPrivate(session, (api, options) =>
        api.GET("/v1/accounts", options),
      );
      if (!accounts) return null;
      return accounts
        .filter(
          ({ kind, archived_at }) => kind === "investment" && !archived_at,
        )
        .map(({ id, name }) => ({ id, name, holdings: loadHoldings(id) }));
    },
  };
}
