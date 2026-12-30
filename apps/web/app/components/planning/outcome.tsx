import { linkClass } from "../overview/tile";
import type { useChanges } from "./use-changes";

export const actionClass = linkClass + " min-h-11 text-sm font-medium";

/** What the last change did, with a way back, or why it failed. */
export function Outcome<List>({
  failed,
  old,
  retry,
  changed,
  editing,
  button,
  run,
}: Pick<
  ReturnType<typeof useChanges<List>>,
  "failed" | "old" | "retry" | "changed" | "editing" | "button" | "run"
>) {
  // A form would save what it was opened with, over the undo.
  const undo = editing ? undefined : changed?.undo;
  return (
    <>
      {failed && (
        <p role="alert" className="mt-3 text-sm font-semibold text-error">
          {failed}
        </p>
      )}
      {old && (
        <p className="mt-3 flex min-h-11 flex-wrap items-center gap-x-3 text-sm">
          <span role="alert">This may be out of date.</span>
          <button className={actionClass} {...button(() => void retry())}>
            Try again
          </button>
        </p>
      )}
      {changed && (
        <p className="mt-3 flex min-h-11 flex-wrap items-center gap-x-3 text-sm">
          <span role="status" tabIndex={-1} data-focus="done">
            {changed.done}
          </span>
          {undo && (
            <button
              data-focus="undo"
              className={actionClass}
              {...button(() => void run(undo(), { done: "Undone." }))}
            >
              Undo
            </button>
          )}
        </p>
      )}
    </>
  );
}
