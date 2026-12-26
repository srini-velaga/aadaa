import { readPrivate } from "../../session/read";
import type { Session } from "../../session/session";
import { readCategory } from "../transactions/filters";

export interface Rule {
  id: string;
  merchant: string;
  category: string;
  /** How many transactions have their category from it. */
  transactions: number;
}

export type RuleResult = { ok: true } | { ok: false; error: string };

const UNCONFIRMED =
  "We could not confirm that it was saved. Reload the page to see how it is now.";

const CHANGED_MEANWHILE =
  "Your transactions changed in the meantime, so nothing was saved. Look at the new number and try again.";

/** Reads and changes which categories the signed-in owner always uses. */
export function ruleSource(session: Session) {
  return {
    list: (): Promise<Rule[] | null> =>
      readPrivate(session, (api, options) =>
        api.GET("/v1/category-rules", options),
      ),

    async change(rule: Rule, chosen: string): Promise<RuleResult> {
      const category = readCategory(chosen);
      if (!category)
        return { ok: false, error: "Choose a category from the list." };
      try {
        const { response } = await session.call((api, options) =>
          api.PUT("/v1/category-rules/{rule_id}", {
            ...options,
            params: { path: { rule_id: rule.id } },
            body: { category, agreed_changes: rule.transactions },
          }),
        );
        if (response.ok) return { ok: true };
        return {
          ok: false,
          error:
            response.status === 409
              ? CHANGED_MEANWHILE
              : response.status === 404
                ? "This was removed in the meantime."
                : "It was not saved. Try again in a moment.",
        };
      } catch {
        return { ok: false, error: UNCONFIRMED };
      }
    },

    async remove(rule: Rule): Promise<RuleResult> {
      try {
        const { response } = await session.call((api, options) =>
          api.DELETE("/v1/category-rules/{rule_id}", {
            ...options,
            params: {
              path: { rule_id: rule.id },
              query: { agreed_changes: rule.transactions },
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
