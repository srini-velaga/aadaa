import { useSyncExternalStore } from "react";
import type { Session } from "../../session/session";

type Outcome = "started" | "refused" | "unsure";

export interface DeletionRequest {
  sessionId: string;
  /**
   * While "checking", nothing was asked of the API yet. "unsure" means that no clear
   * answer came, so the deletion may have started.
   */
  state: "checking" | "waiting" | Outcome;
  /** An earlier request got no clear answer. A later refusal can't settle that one. */
  unsureBefore: boolean;
}

/** Whether a deletion may have started without us knowing. */
export const isUnsure = (request: DeletionRequest | null) =>
  request?.state === "unsure" || request?.unsureBefore === true;

/**
 * The last request to delete everything. It outlives the page and the session, because
 * someone can open another page or be signed out before the answer arrives.
 */
let current: DeletionRequest | null = null;
let stopWatching = () => {};
const listeners = new Set<() => void>();

function replace(next: DeletionRequest | null) {
  current = next;
  for (const listener of listeners) listener();
}

/** Notes a new request, and returns how to note what becomes of it. */
export function trackDeletion(session: Session) {
  const { sessionId } = session.getSnapshot();
  if (!sessionId) return () => {};
  const unsureBefore = isUnsure(current);
  let mine: DeletionRequest = { sessionId, state: "checking", unsureBefore };
  replace(mine);

  // It must not greet whoever signs in next in this tab.
  stopWatching();
  stopWatching = session.subscribe(() => {
    const { flow, sessionId: shown, pendingAction } = session.getSnapshot();
    const signingIn =
      pendingAction === "signing_in" || (flow && flow.step !== "signed_out");
    if (shown === sessionId || !signingIn) return;
    stopWatching();
    replace(null);
  });

  return (next: "waiting" | Outcome) => {
    if (current !== mine) return;
    mine = { sessionId, state: next, unsureBefore };
    replace(mine);
  };
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export const lastDeletion = () => current;

/** The last outcome that was on screen, which is no news on a later visit. */
let told: DeletionRequest | null = null;
export const lastTold = () => told;
export function noteTold(request: DeletionRequest | null) {
  told = request;
}

export const useDeletion = () =>
  useSyncExternalStore(subscribe, lastDeletion, () => null);

export type ShownDeletion = "waiting" | "started" | "unsure";

/** What to tell someone about the deletion once the account no longer opens. */
export function shownDeletion(
  request: DeletionRequest | null,
): ShownDeletion | null {
  const state = request?.state;
  if (state === "waiting" || state === "started") return state;
  return isUnsure(request) ? "unsure" : null;
}
