import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";

export async function loadHistory(session: Session, id: string) {
  const rows = await readPrivate(session, (api, options) =>
    api.GET("/v1/accounts/{account_id}/balances", {
      ...options,
      params: { path: { account_id: id } },
    }),
  );
  return (
    rows?.map(({ amount, currency, as_of, note }) => ({
      amount,
      currency,
      asOfDate: as_of,
      note: note ?? undefined,
    })) ?? null
  );
}
