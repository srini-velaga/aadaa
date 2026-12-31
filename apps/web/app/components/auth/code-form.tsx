"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AlertCircle, Loader2 } from "lucide-react";
import { wentOnFrom } from "../focus";
import type { AuthFieldValidationResult } from "./auth.types";

/** The button of a form, which says what is happening while that takes time. */
export function SubmitButton({
  pending = null,
  children,
}: {
  pending?: string | null;
  children: string;
}) {
  return (
    <button
      type="submit"
      className="mt-5 inline-flex min-h-12 w-full cursor-pointer items-center justify-center gap-2 rounded-full bg-action px-5 py-2.5 text-sm font-semibold text-ivory transition-colors hover:bg-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:bg-muted"
    >
      {pending ? (
        <Loader2
          size={16}
          aria-hidden="true"
          className="shrink-0 motion-safe:animate-spin"
        />
      ) : null}
      {pending ?? children}
    </button>
  );
}

/** Takes one code. The parent handles progress and passes back a refusal. */
export function CodeForm({
  label,
  legend,
  submit,
  pending,
  validate,
  disabled,
  focusFirst = false,
  describedBy,
  refusal = null,
  onSubmit,
}: {
  label: string;
  legend: string;
  submit: string;
  /** What the button says while the code is on its way. */
  pending?: string | null;
  validate: (code: string) => AuthFieldValidationResult;
  disabled: boolean;
  /** For a form that replaces the button that opened it. */
  focusFirst?: boolean;
  /** The text that says which code. It is read with the field. */
  describedBy?: string;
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
    if (refusal && !disabled && !wentOnFrom(formRef.current))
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
          className="block text-sm font-semibold text-ink"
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
          aria-describedby={
            [describedBy, problem && `${id}-problem`]
              .filter(Boolean)
              .join(" ") || undefined
          }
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
        <SubmitButton pending={pending}>{submit}</SubmitButton>
      </fieldset>
    </form>
  );
}
