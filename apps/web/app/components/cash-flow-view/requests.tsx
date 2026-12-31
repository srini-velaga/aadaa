import { useEffect, useRef, useState } from "react";
import type { OverviewSource } from "../overview/reports";

export type Source = Pick<
  OverviewSource,
  "loadBreakdown" | "loadVendors" | "openTransactions" | "sessionId"
> &
  // Only Spending lists merchants.
  Partial<Pick<OverviewSource, "loadMerchants">>;

/** An answer, the version that it is about, and the newest version that was read. */
interface Answer<T> {
  value: T | null;
  of: number;
  latest: number;
  last?: { value: T | null; of: number };
}

/**
 * One cache per mounted view. An answer only fills the slot that requested it. A new
 * version asks again, and the old answer stays until there is another one.
 */
export function useAnswers<T>(
  key: string | undefined,
  read: () => Promise<T | null>,
  version = 0,
) {
  const asked = useRef(new Map<string, number>());
  const [answers, setAnswers] = useState<Record<string, Answer<T>>>({});
  const [tries, countTries] = useState(0);
  // Retry clears a failed answer even when the key and reader stay the same.
  const found = key ? answers[key] : undefined;
  const answer = found?.value;
  useEffect(() => {
    if (!key || asked.current.get(key) === version) return;
    asked.current.set(key, version);
    read()
      .catch(() => null)
      .then((next) => {
        const late = asked.current.get(key) !== version;
        if (!late || next !== null)
          setAnswers((all) => {
            const old = all[key];
            // One that arrives after a newer one was asked for is better than none.
            if (late)
              return old?.value != null
                ? all
                : {
                    ...all,
                    [key]: {
                      value: next,
                      of: version,
                      latest: old?.latest ?? version,
                    },
                  };
            const kept = next === null && old?.value != null;
            return {
              ...all,
              [key]: kept
                ? { ...old, latest: version }
                : {
                    value: next,
                    of: version,
                    latest: version,
                    last: old && { value: old.value, of: old.of },
                  },
            };
          });
      });
  }, [key, read, answer, version, tries]);
  return {
    answer,
    /** The version that the answer is about. */
    of: found?.of ?? version,
    /** The one before it. */
    last: found?.last,
    /** Whether a newer one was asked for and could not be read. */
    behind: !!found && found.of !== found.latest,
    /** Whether a newer one is on its way. */
    reading: !!found && found.latest !== version,
    /** Asks again, and keeps what is there until then. */
    again() {
      if (!key) return;
      asked.current.delete(key);
      countTries((n) => n + 1);
    },
    /** Asks again as if nothing had been read. */
    retry() {
      if (!key) return;
      asked.current.delete(key);
      setAnswers((all) => {
        const next = { ...all };
        delete next[key];
        return next;
      });
    },
  };
}

const AWAY = 60_000;

/**
 * Counts how often someone came back to the page after a while. A bank or an import can
 * have finished by then.
 */
export function useReturns(onReturn?: () => void) {
  const [returns, count] = useState(0);
  const act = useRef(onReturn);
  useEffect(() => {
    act.current = onReturn;
  });
  useEffect(() => {
    let left: number | undefined;
    function changed() {
      if (document.visibilityState === "hidden") {
        left ??= Date.now();
        return;
      }
      const away = left !== undefined && Date.now() - left >= AWAY;
      left = undefined;
      if (!away) return;
      count((n) => n + 1);
      act.current?.();
    }
    document.addEventListener("visibilitychange", changed);
    return () => document.removeEventListener("visibilitychange", changed);
  }, []);
  return returns;
}

export function Pending({
  name = "Cash flow",
  failed,
  retry,
}: {
  name?: string;
  failed: boolean;
  retry: () => void;
}) {
  return failed ? (
    <div className="flex flex-wrap items-center gap-2">
      <p role="alert">{name} could not be loaded.</p>
      <button
        className="min-h-11 rounded-full border border-muted px-4 font-semibold"
        onClick={retry}
      >
        Try again
      </button>
    </div>
  ) : (
    <p className="text-muted" role="status">
      Loading {name.toLowerCase()}…
    </p>
  );
}
