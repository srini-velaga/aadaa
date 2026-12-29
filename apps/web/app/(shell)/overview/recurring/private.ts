import { inTurn } from "../../transactions/private";
import { billSource } from "./bills";
import { readPrivate } from "../../../session/read";
import type { Session } from "../../../session/session";
export function loadRecurring(session: Session) {
  return readPrivate(session, (api, options) =>
    api.GET("/v1/recurring-payments", options),
  );
}
export function recurringSource(session: Session) {
  const owner = session.getSnapshot().sessionId;
  const current = () => owner && owner === session.getSnapshot().sessionId;
  return {
    bills: billSource(session),
    load: () => (current() ? loadRecurring(session) : Promise.resolve(null)),
    save: inTurn()(({ id, dropped }: { id: string; dropped: boolean }) =>
      current()
        ? readPrivate(session, (api, options) =>
            api.PUT("/v1/recurring-payments/{payment_id}", {
              ...options,
              params: { path: { payment_id: id } },
              body: { dropped },
            }),
          )
        : Promise.resolve(null),
    ),
  };
}
