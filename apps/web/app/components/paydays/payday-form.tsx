"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AlertCircle, ChevronRight } from "lucide-react";
import { readAmount } from "../bills/draft";
import { TickList, usePlaces, usePreview } from "../bills/form-parts";
import { money } from "../overview/format";
import { Pills } from "../transactions/pills";
import {
  ERROR_BOX_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import {
  bothDays,
  chooseOtherDay,
  choosePayDay,
  choosePayRhythm,
  includedDeposits,
  monthDay,
  often,
  otherDays,
  payRhythms,
  readPayday,
  setDays,
  status,
  tickDeposit,
  type Payday,
  type PaydayDraft,
  type Paydays,
  type PaydaySource,
  type PayRhythm,
} from "./draft";

const AMOUNTS = [
  { id: "same", label: "Same each time" },
  { id: "varies", label: "Varies" },
] as const;

/** How often pay comes, when it is next and which deposits belong to it. */
export function PaydayForm({
  start,
  before,
  source,
  account,
  onSaved,
  onCancel,
}: {
  start: PaydayDraft;
  /** The payday that is being changed. */
  before?: Payday;
  source: Pick<PaydaySource, "preview" | "save">;
  account: (id: string) => string | undefined;
  /** With the ID of the payday, which a new one gets here. */
  onSaved: (list: Paydays, id: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const [draft, setDraft] = useState(start);
  // The same one when a save is repeated, so that no payday is saved twice.
  const [paydayId] = useState(() => start.id ?? crypto.randomUUID());
  const [save, setSave] = useState<"saving" | { error: string }>();
  const first = useRef<HTMLSelectElement>(null);
  const badDay = draft.nextOn === "";
  const badAmount =
    !draft.varies && draft.amount !== null && !readAmount(draft.amount);
  const asked: PaydayDraft = {
    ...draft,
    // A save without an answer may have stored it, and then it is this one.
    id: paydayId,
    monthDays: setDays(draft),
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
    if (ready) first.current?.focus();
  }, [ready]);
  const saving = save === "saving";
  const change = (next: Partial<PaydayDraft>) => {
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
            Looking for its other deposits…
          </p>
        )}
      </div>
    );

  const { payday } = preview;
  const varies = draft.varies ?? payday.varies;
  const rhythm = draft.rhythm ?? payday.rhythm;
  const nextOn = draft.nextOn ?? payday.due_on;
  const days =
    rhythm === "twice_a_month" && rhythm === payday.rhythm
      ? bothDays(nextOn, asked.monthDays ?? payday.month_days)
      : null;
  const choice = readPayday(draft, preview, before);
  const blocked =
    saving || (retry === null && (!choice || !current || !!error));
  const ticked = includedDeposits(draft, preview);
  const count = others.filter(({ id }) => ticked.has(id)).length;
  const toggle = (id: string) => {
    const next = tickDeposit(draft, preview, id);
    if (next) change(next);
  };
  const into = account(payday.account_id);
  const problem = error ?? (typeof save === "object" ? save.error : undefined);

  async function submit() {
    if (blocked) return;
    if (retry) return retry();
    if (!choice) return;
    setSave("saving");
    const result = await source.save({ id: paydayId, payday: choice });
    if (!result.ok) return setSave({ error: result.error });
    onSaved(result.list, paydayId);
  }

  return (
    <form
      aria-label="Payday"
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
        ref={first}
        id={`${id}-rhythm`}
        value={rhythm}
        disabled={saving}
        onChange={(event) =>
          change(choosePayRhythm(draft, event.target.value as PayRhythm))
        }
        className={INPUT_CLASS}
      >
        {Object.entries(payRhythms).map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>

      <label htmlFor={`${id}-next`} className={`${LABEL_CLASS} mt-5`}>
        Next payday
      </label>
      <input
        id={`${id}-next`}
        type="date"
        max="9999-12-31"
        value={nextOn}
        disabled={saving}
        autoComplete="off"
        aria-invalid={badDay}
        aria-describedby={badDay ? `${id}-next-problem` : undefined}
        onChange={(event) => change(choosePayDay(draft, event.target.value))}
        className={INPUT_CLASS}
      />
      {badDay && (
        <p id={`${id}-next-problem`} className="mt-2 text-sm text-error">
          Enter a whole date.
        </p>
      )}
      {days && (
        <>
          <label htmlFor={`${id}-other`} className={`${LABEL_CLASS} mt-5`}>
            Other payday of the month
          </label>
          <select
            id={`${id}-other`}
            value={days.other}
            // Which day the other one goes with is known once the preview has it.
            disabled={saving || (!asked.monthDays && nextOn !== payday.due_on)}
            onChange={(event) =>
              change(
                chooseOtherDay(
                  draft,
                  { next: days.next, other: +event.target.value },
                  nextOn,
                ),
              )
            }
            className={INPUT_CLASS}
          >
            {otherDays(days.next).map((day) => (
              <option key={day} value={day}>
                {day === 31 ? "Last day" : monthDay(day)}
              </option>
            ))}
          </select>
        </>
      )}

      <Pills
        legend="Amount"
        options={AMOUNTS}
        value={varies ? "varies" : "same"}
        disabled={saving}
        onChange={(amount) => change({ varies: amount === "varies" })}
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
              (payday.varies ? "" : money(payday.expected).replace(/[$,]/g, ""))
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
              Enter an amount, such as 1500.
            </p>
          )}
        </>
      )}

      <p className={`${LABEL_CLASS} mt-5`} aria-hidden>
        {into ? `Deposits into ${into}` : "Deposits of this payday"}
      </p>
      <TickList
        name={into ? `Deposits into ${into}` : "Deposits of this payday"}
        rows={matches}
        ticked={ticked}
        disabled={saving}
        onTick={toggle}
      />
      {others.length > 0 && (
        <details className="group mt-3">
          <summary className="flex min-h-11 w-fit cursor-pointer items-center gap-1 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2">
            {others.length} other {others.length === 1 ? "deposit" : "deposits"}
            {count > 0 && `, ${count} added`}
            <ChevronRight
              size={18}
              aria-hidden
              className="shrink-0 group-open:rotate-90"
            />
          </summary>
          <TickList
            name="Other deposits"
            rows={others}
            ticked={ticked}
            disabled={saving}
            onTick={toggle}
          />
        </details>
      )}

      {problem ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {problem}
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
            (before?.paused_on
              ? `${often(payday)}. Paused, so nothing is expected.`
              : `${often(payday)}. ${status(payday)}, ${payday.varies ? "about " : ""}${money(payday.expected)}`)}
        </p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="submit"
          aria-disabled={blocked}
          className={PRIMARY_BUTTON_CLASS}
        >
          {saving ? "Saving…" : retry ? "Try again" : "Save payday"}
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
