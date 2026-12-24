import { useEffect, useState } from "react";
import type { Session } from "./session";

/**
 * Starts a page's requests once it is on screen. React can repeat a render that
 * waits for data, so starting them there would send each one many times.
 * Pass a function that stays the same between renders.
 */
export function useFirstLoad<T extends object>(
  session: Session,
  load: (session: Session) => T,
) {
  const [started, setStarted] = useState<T>();
  useEffect(() => {
    let current = true;
    queueMicrotask(() => {
      if (current) setStarted(load(session));
    });
    return () => {
      current = false;
    };
  }, [session, load]);
  return started;
}
