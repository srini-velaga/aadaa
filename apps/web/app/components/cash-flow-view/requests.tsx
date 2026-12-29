import { useEffect, useRef, useState } from "react";
import type { OverviewSource } from "../overview/reports";

export type Source = Pick<OverviewSource, "loadBreakdown" | "loadVendors">;

/** One cache per mounted view. An answer only fills the slot that requested it. */
export function useAnswers<T>(
  key: string | undefined,
  read: () => Promise<T | null>,
) {
  const started = useRef(new Set<string>());
  const [answers, setAnswers] = useState<Record<string, T | null>>({});
  useEffect(() => {
    if (!key || started.current.has(key)) return;
    started.current.add(key);
    read()
      .catch(() => null)
      .then((answer) => setAnswers((all) => ({ ...all, [key]: answer })));
  }, [key, read]);
  return {
    answer: key ? answers[key] : undefined,
    retry() {
      if (!key) return;
      started.current.delete(key);
      setAnswers((all) => {
        const next = { ...all };
        delete next[key];
        return next;
      });
    },
  };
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
