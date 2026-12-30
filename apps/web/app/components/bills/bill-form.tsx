"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AlertCircle, ChevronRight } from "lucide-react";
import { schedule as when } from "../overview/history";
import { money } from "../overview/format";
import type { Recurring } from "../overview/payments";
import { Pills } from "../transactions/pills";
import { rhythmNames } from "../transactions/repeats";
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
  type BillSource,
  type Draft,
  type Rhythm,
} from "./draft";
import { TickList, usePlaces, usePreview } from "./form-parts";

const PRICES = [
  { id: "same", label: "Same each time" },
  { id: "varies", label: "Varies" },
] as const;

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
  const ticked = included(draft, preview);
  const count = others.filter(({ id }) => ticked.has(id)).length;
  const toggle = (id: string) => {
    const next = tick(draft, preview, id);
    if (next) change(next);
  };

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
      <TickList
        name="Payments of this bill"
        rows={matches}
        ticked={ticked}
        disabled={saving}
        onTick={toggle}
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
          <TickList
            name="More that could belong"
            rows={others}
            ticked={ticked}
            disabled={saving}
            onTick={toggle}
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
