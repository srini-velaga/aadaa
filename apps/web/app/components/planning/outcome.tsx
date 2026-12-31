import { linkClass } from "../overview/tile";
import type { useChanges } from "./use-changes";

export const actionClass = linkClass + " min-h-11 text-sm font-medium";

/** Says it beside figures that could not be read again. Only one of them announces it. */
export function OutOfDate<List>({
  button,
  retry,
  announce = false,
}: Pick<ReturnType<typeof useChanges<List>>, "button" | "retry"> & {
  announce?: boolean;
}) {
  return (
    <p className="mt-3 flex min-h-11 flex-wrap items-center gap-x-3 text-sm">
      <span role={announce ? "alert" : undefined}>
        This may be out of date.
      </span>
      <button className={actionClass} {...button(() => void retry())}>
        Try again
      </button>
    </p>
  );
}

/** What the last change did, with a way back, or why it failed. */
export function Outcome<List>({
  failed,
  old,
  retry,
  changed,
  editing,
  button,
  run,
  dismiss,
}: Pick<
  ReturnType<typeof useChanges<List>>,
  | "failed"
  | "old"
  | "retry"
  | "changed"
  | "editing"
  | "button"
  | "run"
  | "dismiss"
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
      {old && <OutOfDate button={button} retry={retry} announce />}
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
          <button className={actionClass} {...button(dismiss)}>
            Dismiss
          </button>
        </p>
      )}
    </>
  );
}
