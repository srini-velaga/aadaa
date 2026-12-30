import type {
  MonthlyPlan,
  MonthlyPlanSource,
} from "../../components/monthly-plan/model";
import type { Session } from "../../session/session";
import { inTurn } from "../transactions/private";
import { listRequests } from "./answers";

/** Reads the monthly plan, and turns it on and off. */
export function monthlyPlanSource(session: Session): MonthlyPlanSource {
  const next = inTurn();
  const { load, change } = listRequests<MonthlyPlan>(session, {
    missing: "The plan is not available. Reload the page.",
    reasons: {},
  });
  const turnOff = next(() =>
    change((api, options) => api.DELETE("/v1/monthly-plan", options)),
  );
  return {
    load: () => load((api, options) => api.GET("/v1/monthly-plan", options)),
    turnOn: next((choice) =>
      change((api, options) =>
        api.PUT("/v1/monthly-plan", { ...options, body: choice }),
      ),
    ),
    turnOff: () => turnOff(undefined),
  };
}
