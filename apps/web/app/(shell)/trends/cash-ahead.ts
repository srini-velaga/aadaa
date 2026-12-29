import type {
  CashAhead,
  CashAheadSource,
} from "../../components/cash-ahead/model";
import type { Session } from "../../session/session";
import { inTurn } from "../transactions/private";
import { listRequests } from "./answers";

/** Reads the next 30 days and saves what is planned. */
export function cashAheadSource(session: Session): CashAheadSource {
  const next = inTurn();
  const { load, change } = listRequests<CashAhead>(session, {
    missing: "One of these accounts is gone. Reload the page.",
    reasons: {
      "Choose two different accounts": "Choose two different accounts.",
      "The money has moved already":
        "The money has moved already. Close this and remove the plan instead.",
      "An account is closed": "One of these accounts is archived.",
      "An account is not in USD": "Only accounts in US dollars can be planned.",
      "Money can't leave this account": "Choose another account for “From”.",
      "Choose a day from today on, within a year":
        "Choose a day from today on, within a year.",
      "There are too many planned payments":
        "You have planned 100 payments. Remove one first.",
    },
  });
  return {
    load: () =>
      load((api, options) => api.GET("/v1/cash-projections", options)),
    save: next(({ id, plan }) =>
      change((api, options) =>
        api.PUT("/v1/planned-payments/{plan_id}", {
          ...options,
          params: { path: { plan_id: id } },
          body: plan,
        }),
      ),
    ),
    remove: next((id) =>
      change((api, options) =>
        api.DELETE("/v1/planned-payments/{plan_id}", {
          ...options,
          params: { path: { plan_id: id } },
        }),
      ),
    ),
  };
}
