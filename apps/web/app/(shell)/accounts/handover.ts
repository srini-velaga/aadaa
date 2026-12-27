import type { Session } from "../../session/session";

// The next Accounts page in this tab only. Never put a connection in an address.
let waiting: { owner: string; id: string } | undefined;
export function handOverBank(session: Session, id: string) {
  const owner = session.getSnapshot().sessionId;
  waiting = owner ? { owner, id } : undefined;
}
export function dropBank() {
  waiting = undefined;
}
export function takeBank(session: Session) {
  const bank = waiting;
  dropBank();
  return bank && bank.owner === session.getSnapshot().sessionId
    ? bank.id
    : undefined;
}
