import { useId } from "react";
import { AlertCircle } from "lucide-react";
import { ERROR_BOX_CLASS, SECONDARY_BUTTON_CLASS } from "./transactions.styles";
import type { LeftOutSaveStatus } from "./transactions.types";

/** One button for both directions, so it keeps keyboard focus when the choice changes. */
export function LeaveOutControl({
  leftOut,
  save,
  onLeaveOut,
}: {
  leftOut: boolean;
  save?: LeftOutSaveStatus;
  onLeaveOut: (leftOut: boolean) => void;
}) {
  const id = useId();
  const saving = save?.status === "saving";
  return (
    <section
      aria-labelledby={`${id}-title`}
      className="mt-6 border-t border-ink/10 pt-5"
    >
      <h3 id={`${id}-title`} className="text-sm font-medium text-ink">
        Income and spending
      </h3>
      <p id={`${id}-help`} className="mt-1.5 text-sm leading-6 text-muted">
        {leftOut
          ? "Bring this transaction back to follow the usual rules again."
          : "Leave this transaction out if it is a mistake or someone else’s. It stays in your list."}{" "}
        Balances and net worth do not change.
      </p>
      {save?.status === "failed" ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {save.error}
        </p>
      ) : null}
      <button
        type="button"
        aria-disabled={saving}
        aria-describedby={`${id}-help`}
        onClick={() => {
          if (!saving) onLeaveOut(!leftOut);
        }}
        className={`${SECONDARY_BUTTON_CLASS} mt-4`}
      >
        {leftOut ? "Bring back" : "Leave out"}
      </button>
      <p role="status" className="mt-3 min-h-lh text-sm text-ink">
        {saving
          ? "Saving your choice…"
          : save?.status === "saved"
            ? save.message
            : ""}
      </p>
    </section>
  );
}
