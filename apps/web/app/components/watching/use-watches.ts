import { useCallback, useState } from "react";
import { useAnswers } from "../cash-flow-view/requests";
import type { Watches, WatchSource } from "./model";

const never = async () => null;

/**
 * What the person watches, in the month that is on screen. The last answer stays until
 * the next one arrives, and a month that was read is not asked for again. A new version
 * asks again without a word if that fails, because nothing is known to have changed.
 */
export function useWatches(source?: WatchSource, version = 0) {
  const [month, showMonth] = useState<{ period?: string }>();
  const [round, setRound] = useState(0);
  const period = month?.period;
  const { answer } = useAnswers(
    source && month ? `${round}:${period ?? "latest"}` : undefined,
    source ? () => source.load(period) : never,
    version,
  );
  const [report, setReport] = useState<Watches>();
  if (answer && answer !== report) setReport(answer);
  return {
    /** Undefined until it is known whether there is any. */
    report,
    loading: !!month && answer === undefined,
    failed: answer === null,
    show: useCallback(
      (next?: string) =>
        showMonth((before) =>
          before && before.period === next ? before : { period: next },
        ),
      [],
    ),
    /** Reads every month again, after a change or a failure. */
    refresh: useCallback(() => setRound((value) => value + 1), []),
  };
}
