"use client";

import { AlertCircle } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import {
  ERROR_BOX_CLASS,
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";

/**
 * A form that opens in a tile. It says what is wrong once it is sent, and puts the
 * focus there.
 */
export function PlanningForm<Name extends string>({
  name,
  action,
  note,
  problems,
  save,
  onCancel,
  children,
}: {
  name: string;
  action: string;
  note: ReactNode;
  problems: Record<Name, string | undefined>;
  /** Resolves to what is wrong. After a save, this form is gone. */
  save: () => Promise<string | null | undefined>;
  onCancel: () => void;
  children: (form: {
    /** For the control of a field. */
    field: (name: Name) => object;
    /** Forgets the last failure. */
    changed: () => void;
    row: (name: Name, label: ReactNode, control: ReactNode) => ReactNode;
  }) => ReactNode;
}) {
  const id = useId();
  const [checked, check] = useState(false);
  // Dates that are not whole yet. Their value is empty, as if nobody had typed one.
  const [halfTyped, setHalfTyped] = useState<readonly string[]>([]);
  const [state, setState] = useState<"saving" | { error: string }>();
  const form = useRef<HTMLFormElement>(null);
  useEffect(
    () => form.current?.querySelector<HTMLElement>("input, select")?.focus(),
    [],
  );
  const saving = state === "saving";
  const problemOf = (each: Name) =>
    halfTyped.includes(each) ? "Enter a whole date." : problems[each];

  async function submit() {
    if (saving) return;
    check(true);
    const bad = [
      ...(form.current?.querySelectorAll<HTMLInputElement>("input") ?? []),
    ]
      .filter(({ validity }) => validity.badInput)
      .map((input) => input.name);
    setHalfTyped(bad);
    const wrong = (Object.keys(problems) as Name[]).filter(
      (each) => problems[each] || bad.includes(each),
    );
    if (wrong.length) {
      // The first one on the page.
      form.current
        ?.querySelector<HTMLElement>(
          wrong.map((each) => `[name="${each}"]`).join(","),
        )
        ?.focus();
      return;
    }
    setState("saving");
    const error = await save();
    if (error) setState({ error });
  }

  const changed = () => {
    setState(undefined);
    setHalfTyped([]);
  };
  const field = (each: Name) => ({
    id: `${id}-${each}`,
    name: each,
    disabled: saving,
    className: INPUT_CLASS,
    "aria-invalid": checked && !!problemOf(each),
    "aria-describedby":
      checked && problemOf(each) ? `${id}-${each}-problem` : undefined,
  });
  const row = (each: Name, label: ReactNode, control: ReactNode) => (
    <div>
      <label htmlFor={`${id}-${each}`} className={LABEL_CLASS}>
        {label}
      </label>
      {control}
      {checked && problemOf(each) && (
        <p id={`${id}-${each}-problem`} className="mt-2 text-sm text-error">
          {problemOf(each)}
        </p>
      )}
    </div>
  );

  return (
    <form
      ref={form}
      aria-label={name}
      noValidate
      className="mt-3 rounded-[1.125rem] bg-page p-4"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
        {children({ field, row, changed })}
      </div>
      {typeof state === "object" ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
          <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden />
          {state.error}
        </p>
      ) : (
        <p className="mt-4 text-sm text-muted">{note}</p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          type="submit"
          aria-disabled={saving}
          className={PRIMARY_BUTTON_CLASS}
        >
          {saving ? "Saving…" : action}
        </button>
        <button
          type="button"
          aria-disabled={saving}
          onClick={() => {
            if (!saving) onCancel();
          }}
          className={SECONDARY_BUTTON_CLASS}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
