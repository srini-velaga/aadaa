"use client";

import { useId, useRef, type ReactNode } from "react";
import { AlertCircle } from "lucide-react";
import { ERROR_BOX_CLASS, SECONDARY_BUTTON_CLASS } from "./transactions.styles";
import type {
  AnswerTransfer,
  AnswerTransferInput,
  AnswerTransferResult,
  TransactionTransfer,
  TransferSaveStatus,
} from "./transactions.types";

type Answered = Pick<TransactionTransfer, "state" | "accepted">;

export function transferKey({
  outflowId,
  inflowId,
}: Pick<AnswerTransferInput, "outflowId" | "inflowId">) {
  return `${outflowId}/${inflowId}`;
}

/**
 * Sends an answer again if its response is lost, because repeating one is harmless and
 * only the response says what else changed. A second loss reads as a failure.
 */
export async function sendAnswer(
  send: AnswerTransfer,
  input: AnswerTransferInput,
): Promise<AnswerTransferResult> {
  try {
    return await send(input).catch(() => send(input));
  } catch {
    return {
      ok: false,
      unconfirmed: true,
      error:
        "We could not confirm that your answer was saved. Try it again to be sure.",
    };
  }
}

/** What an answer, or the lack of one, means for the totals. */
export function describeTransfer({ state, accepted }: Answered): string {
  if (state === "matched")
    return accepted
      ? "You said this is the same money, moved. It is not income or spending."
      : "Matched automatically, so it is not income or spending.";
  if (state === "review")
    return accepted
      ? "Two answers claim the same transaction, so neither is used. Choose “Not a transfer” for the wrong pair, or take an answer back."
      : "This may be the same money, moved between your accounts. Until you answer, it can count as income or spending.";
  if (accepted === null) return "This is not treated as a transfer.";
  return accepted
    ? "One side changed after you answered, so your answer is not used. You can take it back."
    : "You said this is not a transfer. Each side follows its own category.";
}

const button = `${SECONDARY_BUTTON_CLASS} aria-pressed:border-ink aria-pressed:bg-mint`;

/** The question about one pair, with the answer that stands. */
export function TransferChoice({
  state,
  accepted,
  save: given,
  label,
  children,
  onAnswer,
}: Answered & {
  save?: TransferSaveStatus;
  /** Names the pair for a screen reader. */
  label: string;
  children: ReactNode;
  onAnswer: (accepted: boolean | null) => void;
}) {
  const id = useId();
  // The API refuses any other answer, because the two are not equal any more.
  const outdated = state === "separate" && accepted === true;
  // What was read since then can show that an unconfirmed answer was saved after all.
  const save =
    given?.status === "failed" &&
    given.unconfirmed &&
    given.accepted === accepted &&
    !outdated
      ? ({ ...given, status: "saved" } as const)
      : given;
  const saving = save?.status === "saving";
  const groupRef = useRef<HTMLDivElement>(null);
  const rejectRef = useRef<HTMLButtonElement>(null);
  function answer(accepted: boolean | null) {
    if (saving) return;
    // This button goes away with the answer, so its focus moves to one that stays.
    if (accepted === null) (rejectRef.current ?? groupRef.current)?.focus();
    onAnswer(accepted);
  }
  const common = {
    type: "button",
    "aria-disabled": saving,
    "aria-describedby": `${id}-note`,
    className: button,
  } as const;
  return (
    <div
      ref={groupRef}
      role="group"
      aria-label={label}
      tabIndex={-1}
      className="rounded-md focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
    >
      {children}
      <p id={`${id}-note`} className="mt-1 text-sm leading-6">
        {describeTransfer({ state, accepted })}
      </p>
      {save?.status === "failed" ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mt-3`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {save.error}
        </p>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-2">
        {outdated || (state === "matched" && accepted === null) ? null : (
          <button
            {...common}
            aria-pressed={accepted === true}
            onClick={() => answer(true)}
          >
            Same money, moved
          </button>
        )}
        {outdated ? null : (
          <button
            {...common}
            ref={rejectRef}
            aria-pressed={accepted === false}
            onClick={() => answer(false)}
          >
            Not a transfer
          </button>
        )}
        {accepted === null ? null : (
          <button {...common} onClick={() => answer(null)}>
            Take back
          </button>
        )}
      </div>
      <p role="status" className="mt-2 min-h-lh text-sm">
        {saving
          ? "Saving your answer…"
          : save?.status === "saved"
            ? save.accepted === null
              ? "Answer taken back."
              : "Answer saved."
            : ""}
      </p>
    </div>
  );
}
