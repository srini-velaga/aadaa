import { useEffect, useRef, useState } from "react";
import type { OverviewSource } from "../overview/reports";

export type Source = Pick<
  OverviewSource,
  "loadBreakdown" | "loadVendors" | "openTransactions" | "sessionId"
>;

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
  const [answers, setAnswers] = useState<
    Record<string, { value: T | null; behind: boolean }>
  >({});
  // Retry clears a failed answer even when the key and reader stay the same.
  const found = key ? answers[key] : undefined;
  const answer = found?.value;
  useEffect(() => {
    if (!key || asked.current.get(key) === version) return;
    asked.current.set(key, version);
    read()
      .catch(() => null)
      .then((next) => {
        if (asked.current.get(key) === version)
          setAnswers((all) => {
            const value = next ?? all[key]?.value ?? null;
            return { ...all, [key]: { value, behind: value !== next } };
          });
      });
  }, [key, read, answer, version]);
  return {
    answer,
    /** Whether a newer one was asked for and could not be read. */
    behind: found?.behind ?? false,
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
