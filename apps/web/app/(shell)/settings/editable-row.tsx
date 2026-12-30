import { AlertCircle } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useAttention } from "../../components/attention";
import {
  ERROR_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../../components/transactions/transactions.styles";
import type { RuleResult } from "./rules";

type Task = "change" | "remove";

/** Saves one thing at a time, and says how it went above the list. */
export function useSaves(reload: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const statusRef = useRef<HTMLParagraphElement>(null);
  useAttention(error || message);

  async function run(work: Promise<RuleResult>, done: string) {
    setBusy(true);
    setError("");
    setMessage("");
    const result = await work;
    setBusy(false);
    if (result.ok) {
      setMessage(done);
      // The row can be gone, and its buttons with it.
      statusRef.current?.focus();
    } else setError(result.error);
    // Also after a failure, because the list may be out of date.
    reload();
  }

  const status = (
    <>
      {error ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mb-4`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {error}
        </p>
      ) : null}
      <p
        ref={statusRef}
        role="status"
        tabIndex={-1}
        className={
          message || busy
            ? "mb-4 w-fit rounded text-sm leading-6 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
            : "sr-only"
        }
      >
        {busy ? "Saving your choice…" : message}
      </p>
    </>
  );
  return { busy, run, status, started: Boolean(busy || error || message) };
}

/** One line of a list, with the panel to change or remove it. */
export function EditableRow({
  name,
  title,
  note,
  icon,
  busy,
  unchanged,
  changeable = true,
  submitLabel,
  onSubmit,
  onReset,
  children,
}: {
  /** What the buttons are about, for screen readers. */
  name: string;
  title: string;
  note: string;
  icon?: ReactNode;
  busy: boolean;
  /** Whether there is nothing to save yet. */
  unchanged: boolean;
  /** Without it, the row can only be removed. */
  changeable?: boolean;
  submitLabel: (task: Task) => string;
  onSubmit: (task: Task) => void;
  onReset: () => void;
  children: (task: Task) => ReactNode;
}) {
  const id = useId();
  const [task, setTask] = useState<Task | null>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const changeRef = useRef<HTMLButtonElement>(null);
  const removeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (task) panelRef.current?.focus();
  }, [task]);

  // Buttons stay focusable while busy, so that a failure keeps the person's place.
  function press(pressed: Task) {
    if (busy) return;
    if (task === pressed) close();
    else setTask(pressed);
  }

  function close() {
    (task === "remove" ? removeRef : changeRef).current?.focus();
    setTask(null);
    onReset();
  }

  return (
    <li className="border-t border-ink/10 py-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-1 basis-48 items-center gap-3">
          {icon}
          <div className="min-w-0">
            <p id={`${id}-name`} className="font-medium">
              {title}
            </p>
            <p className="mt-0.5 text-sm text-muted">{note}</p>
          </div>
        </div>
        <div className="flex gap-2">
          {changeable ? (
            <button
              type="button"
              ref={changeRef}
              aria-label={`Change ${name}`}
              aria-expanded={task === "change"}
              aria-disabled={busy}
              onClick={() => press("change")}
              className={SECONDARY_BUTTON_CLASS}
            >
              Change
            </button>
          ) : null}
          <button
            type="button"
            ref={removeRef}
            aria-label={`Remove ${name}`}
            aria-expanded={task === "remove"}
            aria-disabled={busy}
            onClick={() => press("remove")}
            className={SECONDARY_BUTTON_CLASS}
          >
            Remove
          </button>
        </div>
      </div>
      {task ? (
        <div
          ref={panelRef}
          tabIndex={-1}
          role="group"
          aria-labelledby={`${id}-name`}
          className="mt-4 rounded-2xl bg-page p-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          {children(task)}
          <div className="mt-4 flex flex-wrap gap-2">
            <button
              type="button"
              aria-disabled={busy}
              disabled={task === "change" && unchanged}
              onClick={() => busy || onSubmit(task)}
              className={`${PRIMARY_BUTTON_CLASS} disabled:cursor-not-allowed disabled:bg-muted`}
            >
              {submitLabel(task)}
            </button>
            <button
              type="button"
              aria-disabled={busy}
              onClick={() => busy || close()}
              className={SECONDARY_BUTTON_CLASS}
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
    </li>
  );
}
