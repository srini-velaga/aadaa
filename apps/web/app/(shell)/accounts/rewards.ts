import { inTurn } from "../transactions/private";
import { limitReached } from "../../session/limit";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import type { Card, Entry, Source } from "../../components/card-rewards/model";

export function rewardsSource(session: Session) {
  const owner = session.getSnapshot().sessionId;
  const current = () => owner && owner === session.getSnapshot().sessionId;
  const next = inTurn();
  const pending = new Map<string, { details: string; id: string }>();
  const load = () =>
    current()
      ? readPrivate(session, (api, options) =>
          api.GET("/v1/card-rewards", options),
        )
      : Promise.resolve(null);
  function result({
    data,
    response,
    error,
  }: {
    data?: Card;
    response: Response;
    error?: unknown;
  }) {
    if (response.ok && data) return data;
    if (response.status === 409 || response.status === 404)
      return "This card has changed. Reload the page.";
    return limitReached(error) ?? "Could not be saved. Try again.";
  }
  const pick = next(
    async ({
      account_id,
      card_id,
    }: {
      account_id: string;
      card_id: string;
    }) => {
      if (!current()) return "This card has changed. Reload the page.";
      return result(
        await session.call((api, options) =>
          api.PUT("/v1/accounts/{account_id}/card", {
            ...options,
            params: { path: { account_id } },
            body: { card_id },
          }),
        ),
      );
    },
  );
  const add = next(
    async ({ account_id, entry }: { account_id: string; entry: Entry }) => {
      if (!current()) return "This card has changed. Reload the page.";
      const details = JSON.stringify(entry);
      const previous = pending.get(account_id);
      const request_id =
        previous?.details === details ? previous.id : crypto.randomUUID();
      pending.set(account_id, { details, id: request_id });
      const saved = result(
        await session.call((api, options) =>
          api.POST("/v1/accounts/{account_id}/card/rates", {
            ...options,
            params: { path: { account_id } },
            body: { ...entry, request_id },
          }),
        ),
      );
      if (typeof saved !== "string") pending.delete(account_id);
      return saved;
    },
  );
  const remove = next(async (path: { account_id: string; rate_id: string }) => {
    if (!current()) return null;
    const { response } = await session.call((api, options) =>
      api.DELETE("/v1/accounts/{account_id}/card/rates/{rate_id}", {
        ...options,
        params: { path },
      }),
    );
    return response.ok ? load() : null;
  });
  return {
    load: () => next(load)(undefined),
    products: () =>
      current()
        ? readPrivate(session, (api, options) =>
            api.GET("/v1/card-products", options),
          )
        : Promise.resolve(null),
    pick: (account_id: string, card_id: string) =>
      pick({ account_id, card_id }),
    add: (account_id: string, entry: Entry) => add({ account_id, entry }),
    remove: (account_id: string, rate_id: string) =>
      remove({ account_id, rate_id }),
  } satisfies Source;
}
