"use client";

import { useEffect, useRef, useState } from "react";
import type { Payment } from "../overview/payments";
import { SECONDARY_BUTTON_CLASS } from "../transactions/transactions.styles";
import { BillForm } from "./bill-form";
import { changeBill, newBill, undoBill, type BillSource } from "./draft";

type State =
  | { step: "closed" | "undoing" | "undone" }
  // As it was before the form, also if a save without an answer changed it since.
  | { step: "open"; before?: Payment }
  | {
      step: "saved";
      id: string;
      before?: Payment;
      now: readonly Payment[];
      error?: string;
    };

/** Makes a transaction recurring, or changes the schedule that it is part of. */
export function BillControl({
  transactionId,
  payment,
  source,
}: {
  transactionId: string;
  payment?: Payment;
  source: BillSource;
}) {
  const [state, setState] = useState<State>({ step: "closed" });
  const button = useRef<HTMLButtonElement>(null);
  const undo = useRef<HTMLButtonElement>(null);
  // The form takes the focus along when it goes, so it moves to what is there next.
  const { step } = state;
  const before = useRef(step);
  useEffect(() => {
    if (before.current === "open")
      (step === "saved" ? undo : button).current?.focus();
    before.current = step;
  }, [step]);

  if (state.step === "open")
    return (
      <BillForm
        start={state.before ? changeBill(state.before) : newBill(transactionId)}
        source={source}
        onSaved={(list, id) => {
          const { before } = state;
          setState({ step: "saved", id, before, now: list.payments });
        }}
        onCancel={() => {
          setState({ step: "closed" });
        }}
      />
    );
  const waiting = state.step === "undoing";
  return (
    <div className="mt-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          ref={button}
          type="button"
          aria-disabled={waiting}
          onClick={() => {
            if (!waiting) setState({ step: "open", before: payment });
          }}
          className={SECONDARY_BUTTON_CLASS}
        >
          {payment ? "Change schedule" : "Make recurring"}
        </button>
        {state.step === "saved" && (
          <button
            ref={undo}
            type="button"
            onClick={async () => {
              setState({ step: "undoing" });
              button.current?.focus();
              const result = await undoBill(
                source,
                state.id,
                state.before,
                state.now,
              );
              setState(
                result.ok
                  ? { step: "undone" }
                  : { ...state, error: result.error },
              );
            }}
            className={SECONDARY_BUTTON_CLASS}
          >
            Undo
          </button>
        )}
      </div>
      <p
        role={state.step === "saved" && state.error ? "alert" : "status"}
        className="mt-2 min-h-lh text-sm"
      >
        {state.step === "saved"
          ? (state.error ?? "Schedule saved.")
          : waiting
            ? "Undoing…"
            : state.step === "undone"
              ? "Undone."
              : ""}
      </p>
    </div>
  );
}
