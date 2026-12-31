import type { Quarter } from "../../components/card-rewards/model";
import type { Session } from "../../session/session";

/** One visit in this tab, by the same owner only. */
function handover<T = string>() {
  let waiting: { owner: string; id: T } | undefined;
  function drop() {
    waiting = undefined;
  }
  return {
    drop,
    send(session: Session, id: T) {
      const owner = session.getSnapshot().sessionId;
      waiting = owner ? { owner, id } : undefined;
    },
    take(session: Session) {
      const next = waiting;
      drop();
      return next && next.owner === session.getSnapshot().sessionId
        ? next.id
        : undefined;
    },
  };
}
export const {
  send: handOverBank,
  drop: dropBank,
  take: takeBank,
} = handover();

export const quarter = handover<Quarter>();
export const payment = handover();
/** The account that Investments opens. */
export const investment = handover();
