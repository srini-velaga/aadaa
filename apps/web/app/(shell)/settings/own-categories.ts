import type { components } from "@finance/api-client";
import type { NewCategory } from "../../components/transactions/transactions.types";
import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { isNameTaken, NAME_TAKEN } from "../transactions/own-categories";
import { CHANGED_MEANWHILE, UNCONFIRMED, type RuleResult } from "./rules";

/** One that the owner added, with how much is in it. */
export type OwnCategory = components["schemas"]["OwnCategoryUse"];

/** Reads, changes and removes the signed-in owner's own categories. */
export function ownCategoryUse(session: Session) {
  return {
    list: (): Promise<OwnCategory[] | null> =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/categories/use", options),
      ),

    async change(
      { id, transactions }: OwnCategory,
      { name, countsAs }: NewCategory,
    ): Promise<RuleResult> {
      try {
        const { response, error } = await session.call((api, options) =>
          api.PUT("/v1/categories/{category_id}", {
            ...options,
            params: { path: { category_id: id } },
            body: { name, counts_as: countsAs, agreed_changes: transactions },
          }),
        );
        if (response.ok) return { ok: true };
        return {
          ok: false,
          error: isNameTaken(error)
            ? NAME_TAKEN
            : response.status === 409
              ? CHANGED_MEANWHILE
              : response.status === 404
                ? "This was removed in the meantime."
                : "It was not saved. Try again in a moment.",
        };
      } catch {
        return { ok: false, error: UNCONFIRMED };
      }
    },

    async remove({ id, transactions }: OwnCategory): Promise<RuleResult> {
      try {
        const { response } = await session.call((api, options) =>
          api.DELETE("/v1/categories/{category_id}", {
            ...options,
            params: {
              path: { category_id: id },
              query: { agreed_changes: transactions },
            },
          }),
        );
        if (response.ok) return { ok: true };
        return {
          ok: false,
          error:
            response.status === 409
              ? CHANGED_MEANWHILE
              : "It was not removed. Try again in a moment.",
        };
      } catch {
        return { ok: false, error: UNCONFIRMED };
      }
    },
  };
}
