import { useCallback, useEffect, useRef } from "react";
import { useAnswers } from "../cash-flow-view/requests";

/**
 * Loads figures that also depend on something else on the page. It remembers the version
 * of that when it asked, because it can change while the answer is on its way.
 */
export function useVersionedAnswers<List>(
  name: string,
  load: () => Promise<List | "none" | null>,
  version: number,
) {
  const latest = useRef(version);
  useEffect(() => {
    latest.current = version;
  }, [version]);
  const ask = useCallback(async () => {
    const about = latest.current;
    const list = await load();
    return list && { list, about };
  }, [load]);
  return useAnswers(name, ask);
}

/** Reads again when there is another version than the one that is shown. */
export function useNewVersion(
  version: number,
  about: number,
  readAgain: () => unknown,
) {
  const read = useRef(about);
  useEffect(() => {
    if (read.current === version) return;
    read.current = version;
    void readAgain();
  }, [version, readAgain]);
}
