import type { ReactNode, Ref } from "react";
import { LINK_BUTTON_CLASS } from "./transactions/transactions.styles";

/**
 * What a change did, beside what was changed, with a way back. It stays until someone
 * dismisses it or changes something else, and it never lies over a control.
 */
export function Feedback({
  ref,
  children,
  problem,
  busy = false,
  announce = true,
  onUndo,
  onDismiss,
}: {
  /** The words, which can take the focus when what had it is gone. */
  ref?: Ref<HTMLParagraphElement>;
  /** Without any, only the place for the announcement is there. */
  children: ReactNode;
  /** Why the change could not be undone. */
  problem?: string | null;
  /** While it is being undone. */
  busy?: boolean;
  announce?: boolean;
  /** Left out where the change can't be undone here. */
  onUndo?: () => void;
  onDismiss: () => void;
}) {
  return (
    <div
      className={
        children
          ? "flex flex-wrap items-center gap-x-2 rounded-2xl border border-action bg-white px-4 py-1.5 text-sm leading-6 wrap-anywhere"
          : "sr-only"
      }
    >
      <p
        ref={ref}
        role={announce ? "status" : undefined}
        tabIndex={-1}
        className="min-w-0 grow basis-40 rounded-lg py-2 font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        {children}
      </p>
      {children && (
        <div className="-mx-2 flex flex-wrap">
          {onUndo && (
            <button
              type="button"
              aria-disabled={busy}
              onClick={() => busy || onUndo()}
              className={LINK_BUTTON_CLASS}
            >
              {busy ? "Undoing…" : "Undo"}
            </button>
          )}
          <button
            type="button"
            aria-disabled={busy}
            onClick={() => busy || onDismiss()}
            className={LINK_BUTTON_CLASS}
          >
            Dismiss
          </button>
        </div>
      )}
      {problem && (
        <p role="alert" className="basis-full pb-2 text-error">
          {problem}
        </p>
      )}
    </div>
  );
}
