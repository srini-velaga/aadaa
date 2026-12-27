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
export const {
  send: handOverBank,
  drop: dropBank,
  take: takeBank,
} = handover();

export const payment = handover();
