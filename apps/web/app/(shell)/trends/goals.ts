import type { Goals, GoalSource } from "../../components/goals/model";
import type { Session } from "../../session/session";
import { inTurn } from "../transactions/private";
import { listRequests } from "./answers";

/** Reads and saves the savings goals. */
export function goalSource(session: Session): GoalSource {
  const next = inTurn();
  const { load, change } = listRequests<Goals>(session, {
    missing: "This goal is gone. Reload the page.",
    reasons: {
      "Choose a day within 50 years": "Choose a day within 50 years.",
      "Choose a day up to today": "Choose a day up to today.",
      "The date is before the first month": "This is before the first month.",
      "There is not that much to take out": "There is not that much in it.",
      "There are too many goals": "You have 20 goals. Remove one first.",
      "There is too much progress":
        "This goal has 500 updates. Remove one first.",
    },
  });
  return {
    load: () => load((api, options) => api.GET("/v1/savings-goals", options)),
    save: next(({ id, goal, isNew = false }) =>
      change((api, options) =>
        api.PUT("/v1/savings-goals/{goal_id}", {
          ...options,
          params: { path: { goal_id: id } },
          body: { ...goal, is_new: isNew },
        }),
      ),
    ),
    remove: next((id) =>
      change((api, options) =>
        api.DELETE("/v1/savings-goals/{goal_id}", {
          ...options,
          params: { path: { goal_id: id } },
        }),
      ),
    ),
    saveProgress: next(({ goal, id, progress }) =>
      change((api, options) =>
        api.PUT("/v1/savings-goals/{goal_id}/progress/{progress_id}", {
          ...options,
          params: { path: { goal_id: goal, progress_id: id } },
          body: progress,
        }),
      ),
    ),
    removeProgress: next(({ goal, id }) =>
      change((api, options) =>
        api.DELETE("/v1/savings-goals/{goal_id}/progress/{progress_id}", {
          ...options,
          params: { path: { goal_id: goal, progress_id: id } },
        }),
      ),
    ),
  };
}
