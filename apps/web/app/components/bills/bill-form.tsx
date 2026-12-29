"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AlertCircle, ChevronRight } from "lucide-react";
import { schedule as when } from "../overview/history";
import { exactMoney, money } from "../overview/format";
import { merchant, type Payment, type Recurring } from "../overview/payments";
import { magnitude } from "../cash-flow-view/model";
import { Pills } from "../transactions/pills";
import { rhythmNames } from "../transactions/repeats";
import { formatTransactionDate } from "../transactions/transactions.format";
import {
  ERROR_BOX_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import {
  chooseDay,
  chooseRhythm,
  included,
  readAmount,
  readSchedule,
  tick,
  type BillPreview,
  type BillSource,
  type Draft,
  type PreviewBill,
  type Rhythm,
} from "./draft";

const TYPING_DELAY_MS = 300;
/** The rest is one press away, so that the button to save stays near on a phone. */
const FIRST = 6;
const PRICES = [
  { id: "same", label: "Same each time" },
  { id: "varies", label: "Varies" },
] as const;

/** Asks what the draft would do, once the person stops changing it. */
function usePreview(draft: Draft, usable: boolean, preview: PreviewBill) {
  const [known, setKnown] = useState<BillPreview>();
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

type Row = Payment["transactions"][number];
function Payments({
  name,
  rows,
  draft,
  preview,
  disabled,
  onChange,
}: {
  name: string;
  rows: readonly Row[];
  draft: Draft;
  preview: BillPreview;
  disabled: boolean;
  onChange: (draft: Draft) => void;
}) {
  const [all, setAll] = useState(false);
  const ticked = included(draft, preview);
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
                  // The last one says whom the bill is from.
                  disabled={disabled || (checked && ticked.size === 1)}
                  onChange={() => {
                    const next = tick(draft, preview, row.id);
                    if (next) onChange(next);
                  }}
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
function usePlaces(preview: BillPreview | undefined) {
  const [places, setPlaces] = useState<{
    seen?: BillPreview;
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

/** How often a bill comes, when it is next and which payments belong to it. */
export function BillForm({
  start,
  source,
  onSaved,
  onCancel,
}: {
  start: Draft;
  source: Pick<BillSource, "preview" | "save">;
  /** With the ID of the schedule, which a new one gets here. */
  onSaved: (list: Recurring, id: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(start);
  // The same one when a save is repeated, so that no bill is saved twice.
  const [scheduleId] = useState(() => start.id ?? crypto.randomUUID());
  const [save, setSave] = useState<"saving" | { error: string }>();
  const rhythmRef = useRef<HTMLSelectElement>(null);
  const badDay = draft.nextOn === "";
  const badAmount =
    !draft.varies && draft.amount !== null && !readAmount(draft.amount);
  const asked: Draft = {
    ...draft,
    // A save without an answer may have stored it, and then it is this one.
    id: scheduleId,
    amount:
      draft.varies || draft.amount === null ? null : readAmount(draft.amount),
  };
  const { preview, current, error, retry } = usePreview(
    asked,
    !badDay && !badAmount,
    source.preview,
  );
  const { matches, others } = usePlaces(preview);
  const ready = preview !== undefined;
  useEffect(() => {
    if (ready) rhythmRef.current?.focus();
  }, [ready]);
  const saving = save === "saving";
  const change = (next: Partial<Draft>) => {
    setSave(undefined);
    setDraft({ ...draft, ...next });
  };

  if (!preview)
    return (
      <div className="mt-4">
        {error ? (
          <>
            <p role="alert" className={ERROR_BOX_CLASS}>
              <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
              {error}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              {retry && (
                <button
                  type="button"
                  className={SECONDARY_BUTTON_CLASS}
                  onClick={retry}
                >
                  Try again
                </button>
              )}
              <button
                type="button"
                className={SECONDARY_BUTTON_CLASS}
                onClick={onCancel}
              >
                Close
              </button>
            </div>
          </>
        ) : (
          <p role="status" className="min-h-40 text-sm text-muted">
            Looking for its other payments…
          </p>
        )}
      </div>
    );

  const { payment } = preview;
  const varies = draft.varies ?? payment.varies;
  const schedule = readSchedule(draft, preview);
  const blocked =
    saving || (retry === null && (!schedule || !current || !!error));
  const count = others.filter(({ id }) =>
    included(draft, preview).has(id),
  ).length;

  async function submit() {
    if (blocked) return;
    if (retry) return retry();
    if (!schedule) return;
    setSave("saving");
    const result = await source.save({ id: scheduleId, schedule });
    if (!result.ok) return setSave({ error: result.error });
    onSaved(result.list, scheduleId);
  }

  return (
    <form
      aria-label="Schedule"
      noValidate
      className="mt-4"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <label htmlFor={`${id}-rhythm`} className={LABEL_CLASS}>
        How often
      </label>
      <select
        ref={rhythmRef}
        id={`${id}-rhythm`}
        value={draft.rhythm ?? payment.rhythm}
        disabled={saving}
        onChange={(event) =>
          change(chooseRhythm(draft, event.target.value as Rhythm))
        }
        className={INPUT_CLASS}
      >
        {Object.entries(rhythmNames).map(([rhythm, label]) => (
          <option key={rhythm} value={rhythm}>
            {label}
          </option>
        ))}
      </select>

      <label htmlFor={`${id}-next`} className={`${LABEL_CLASS} mt-5`}>
        Next payment
      </label>
      <input
        id={`${id}-next`}
        type="date"
        max="9999-12-31"
        value={draft.nextOn ?? payment.next_on ?? ""}
        disabled={saving}
        autoComplete="off"
        aria-invalid={badDay}
        aria-describedby={badDay ? `${id}-next-problem` : undefined}
        onChange={(event) => change(chooseDay(draft, event.target.value))}
        className={INPUT_CLASS}
      />
      {badDay && (
        <p id={`${id}-next-problem`} className="mt-2 text-sm text-error">
          Enter a whole date.
        </p>
      )}

      <Pills
        legend="Amount"
        options={PRICES}
        value={varies ? "varies" : "same"}
        disabled={saving}
        onChange={(price) => change({ varies: price === "varies" })}
      />
      {!varies && (
        <>
          <label htmlFor={`${id}-amount`} className={`${LABEL_CLASS} mt-5`}>
            Next amount
          </label>
          <input
            id={`${id}-amount`}
            type="text"
            inputMode="decimal"
            value={
              draft.amount ??
              (payment.varies
                ? ""
                : money(payment.expected).replace(/[$,]/g, ""))
            }
            disabled={saving}
            autoComplete="off"
            aria-invalid={badAmount}
            aria-describedby={badAmount ? `${id}-amount-problem` : undefined}
            onChange={(event) =>
              change({ amount: event.target.value, varies: false })
            }
            className={INPUT_CLASS}
          />
          {badAmount && (
            <p id={`${id}-amount-problem`} className="mt-2 text-sm text-error">
              Enter an amount, such as 142.80.
            </p>
          )}
        </>
      )}

      <p className={`${LABEL_CLASS} mt-5`} aria-hidden>
        Payments of this bill
      </p>
      <Payments
        name="Payments of this bill"
        rows={matches}
        draft={draft}
        preview={preview}
        disabled={saving}
        onChange={change}
      />
      {others.length > 0 && (
        <details className="group mt-3">
          <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2">
            {others.length} more that could belong
            {count > 0 && `, ${count} added`}
            <ChevronRight
              size={18}
              aria-hidden
              className="shrink-0 group-open:rotate-90"
            />
          </summary>
          <Payments
            name="More that could belong"
            rows={others}
            draft={draft}
            preview={preview}
            disabled={saving}
            onChange={change}
          />
        </details>
      )}

      {error || (typeof save === "object" && save.error) ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {error ?? (typeof save === "object" && save.error)}
        </p>
      ) : (
        <p
          role="status"
          className={
            "mt-4 min-h-lh font-semibold " + (current ? "" : "opacity-60")
          }
        >
          {!badDay &&
            !badAmount &&
            when(payment) +
              (payment.stopped
                ? ""
                : `, ${payment.varies ? "about " : ""}${money(payment.expected)}`)}
        </p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="submit"
          aria-disabled={blocked}
          className={PRIMARY_BUTTON_CLASS}
        >
          {saving ? "Saving…" : retry ? "Try again" : "Save schedule"}
        </button>
        <button
          type="button"
          onClick={() => {
            if (!saving) onCancel();
          }}
          aria-disabled={saving}
          className={SECONDARY_BUTTON_CLASS}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
