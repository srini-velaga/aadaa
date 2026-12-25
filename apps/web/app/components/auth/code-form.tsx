"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AlertCircle } from "lucide-react";
import type { AuthFieldValidationResult } from "./auth.types";

/** Takes one code. The parent handles progress and passes back a refusal. */
export function CodeForm({
  label,
  legend,
  submit,
  validate,
  disabled,
  focusFirst = false,
  refusal = null,
  onSubmit,
}: {
  label: string;
  legend: string;
  submit: string;
  validate: (code: string) => AuthFieldValidationResult;
  disabled: boolean;
  /** For a form that replaces the button that opened it. */
  focusFirst?: boolean;
  /** Why the last code was not accepted. */
  refusal?: string | null;
  onSubmit: (code: string) => void;
}) {
  const id = useId();
  const formRef = useRef<HTMLFormElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState("");
  const [invalid, setInvalid] = useState<string | null>(null);
  const problem = invalid ?? refusal;

  useEffect(() => {
    if (focusFirst) inputRef.current?.focus();
  }, [focusFirst]);

  useEffect(() => {
    if (!refusal || disabled) return;
    // Someone may have gone on to another part of the page while the code was checked.
    // Otherwise nothing has the focus, because the form was disabled.
    const { activeElement } = document;
    if (
      activeElement === document.body ||
      formRef.current?.contains(activeElement)
    )
      inputRef.current?.focus();
  }, [refusal, disabled]);

  return (
    <form
      ref={formRef}
      noValidate
      className="mt-6"
      onSubmit={(event) => {
        event.preventDefault();
        const result = validate(draft);
        setInvalid(result.ok ? null : result.error);
        if (result.ok) onSubmit(result.value);
        else inputRef.current?.focus();
      }}
    >
      <fieldset disabled={disabled}>
        <legend className="sr-only">{legend}</legend>
        <label
          htmlFor={`${id}-code`}
          className="block text-sm font-medium text-ink"
        >
          {label}
        </label>
        <input
          ref={inputRef}
          id={`${id}-code`}
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          value={draft}
          onChange={(event) => {
            setDraft(event.target.value);
            setInvalid(null);
          }}
          aria-required="true"
          aria-invalid={problem ? "true" : undefined}
          aria-describedby={problem ? `${id}-problem` : undefined}
          className={`mt-2 block min-h-12 w-full rounded-xl border bg-white px-4 py-2.5 text-center font-mono text-lg tracking-[0.22em] text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 ${
            problem ? "border-warning" : "border-muted"
          }`}
        />
        {problem ? (
          <p
            id={`${id}-problem`}
            role="alert"
            className="mt-2 flex items-start gap-1.5 text-xs font-medium text-warning"
          >
            <AlertCircle size={14} aria-hidden className="mt-0.5 shrink-0" />
            {problem}
          </p>
        ) : null}
        <button
          type="submit"
          className="mt-5 inline-flex min-h-11 w-full cursor-pointer items-center justify-center rounded-full bg-action px-5 py-2.5 text-sm font-medium text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
        >
          {submit}
        </button>
      </fieldset>
    </form>
  );
}
