import type { Session } from "../../session/session";

/** One visit in this tab, by the same owner only. */
function handover() {
  let waiting: { owner: string; id: string } | undefined;
  function drop() {
    waiting = undefined;
  }
  return {
    drop,
    send(session: Session, id: string) {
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

/** One recurring payment, for its own page. */
export const payment = handover();
/** The account that Investments opens. */
export const investment = handover();
