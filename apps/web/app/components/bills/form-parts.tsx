"use client";

import { useEffect, useRef, useState } from "react";
import { magnitude } from "../cash-flow-view/model";
import { exactMoney } from "../overview/format";
import { merchant, type Payment } from "../overview/payments";
import { formatTransactionDate } from "../transactions/transactions.format";
import { SECONDARY_BUTTON_CLASS } from "../transactions/transactions.styles";

const TYPING_DELAY_MS = 300;
/** The rest is one press away, so that the button to save stays near on a phone. */
const FIRST = 6;

export type PreviewAnswer<Preview> =
  | { ok: true; preview: Preview }
  | {
      ok: false;
      error: string;
      /** The same question gets the same answer. */
      refused?: boolean;
    };

/** Asks what the draft would do, once the person stops changing it. */
export function usePreview<Draft, Preview>(
  draft: Draft,
  usable: boolean,
  preview: (draft: Draft) => Promise<PreviewAnswer<Preview>>,
) {
  const [known, setKnown] = useState<Preview>();
  const [answer, setAnswer] = useState<{ key: string; error?: string }>();
  const [refused, setRefused] = useState(false);
  const [round, setRound] = useState(0);
  const key = JSON.stringify([draft, round]);
  const first = useRef(true);
  const ask = useRef(preview);
  useEffect(() => {
    ask.current = preview;
  });
  useEffect(() => {
    if (!usable) return;
    let wanted = true;
    const timer = setTimeout(
      async () => {
        const [asked] = JSON.parse(key) as [Draft];
        const result = await ask.current(asked);
        if (!wanted) return;
        if (result.ok) setKnown(result.preview);
        setRefused(!result.ok && Boolean(result.refused));
        setAnswer({ key, error: result.ok ? undefined : result.error });
      },
      first.current ? 0 : TYPING_DELAY_MS,
    );
    first.current = false;
    return () => {
      wanted = false;
      clearTimeout(timer);
    };
  }, [key, usable]);
  const current = usable && answer?.key === key;
  return {
    preview: known,
    current,
    error: current ? answer.error : undefined,
    retry:
      current && answer.error && !refused ? () => setRound(round + 1) : null,
  };
}

export type Row = Payment["transactions"][number];
/** Transactions to tick, such as the payments of a bill. */
export function TickList({
  name,
  rows,
  ticked,
  disabled,
  onTick,
}: {
  name: string;
  rows: readonly Row[];
  ticked: ReadonlySet<string>;
  disabled: boolean;
  onTick: (id: string) => void;
}) {
  const [all, setAll] = useState(false);
  return (
    <>
      <ul
        aria-label={name}
        className="mt-1.5 divide-y divide-ink/10 rounded-2xl bg-white px-4"
      >
        {(all ? rows : rows.slice(0, FIRST)).map((row) => {
          const checked = ticked.has(row.id);
          return (
            <li key={row.id}>
              <label className="flex min-h-12 cursor-pointer items-center gap-3 py-2 has-disabled:cursor-default">
                <input
                  type="checkbox"
                  checked={checked}
                  // The last one says whom it is from.
                  disabled={disabled || (checked && ticked.size === 1)}
                  onChange={() => onTick(row.id)}
                  className="size-5 shrink-0 accent-action focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
                />
                <span className="min-w-0 flex-1 text-sm">
                  {merchant(row.merchant ?? "")}
                  <span className="block text-xs leading-5 text-muted">
                    {formatTransactionDate(row.posted_on)}
                  </span>
                </span>
                <span className="shrink-0 text-sm tabular-nums">
                  {exactMoney(magnitude(row.amount))}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {rows.length > FIRST && (
        <button
          type="button"
          aria-expanded={all}
          onClick={() => setAll(!all)}
          className={`${SECONDARY_BUTTON_CLASS} mt-3`}
        >
          {all ? "Show fewer" : `Show all ${rows.length}`}
        </button>
      )}
    </>
  );
}

/** Each payment stays where it was first shown, so that nothing jumps when it is ticked. */
export function usePlaces<
  Preview extends { matches: readonly Row[]; others: readonly Row[] },
>(preview: Preview | undefined) {
  const [places, setPlaces] = useState<{
    seen?: Preview;
    matches: readonly Row[];
    others: readonly Row[];
  }>({ matches: [], others: [] });
  if (preview && places.seen !== preview) {
    const known = new Set(
      [...places.matches, ...places.others].map(({ id }) => id),
    );
    const add = (rows: readonly Row[], more: readonly Row[]) =>
      [...rows, ...more.filter(({ id }) => !known.has(id))].sort(
        (a, b) =>
          b.posted_on.localeCompare(a.posted_on) || b.id.localeCompare(a.id),
      );
    setPlaces({
      seen: preview,
      matches: add(places.matches, preview.matches),
      others: add(places.others, preview.others),
    });
  }
  return places;
}
