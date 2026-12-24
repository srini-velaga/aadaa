"use client";

import { useId, useRef, useState } from "react";
import { AlertCircle } from "lucide-react";
import { validateEmailCode } from "./auth.validation";

/** Takes the emailed code. The panel around it handles progress and failures. */
export function EmailCodeForm({
  disabled,
  onSubmit,
}: {
  disabled: boolean;
  onSubmit: (code: string) => void;
}) {
  const id = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  return (
    <form
      noValidate
      className="mt-6"
      onSubmit={(event) => {
        event.preventDefault();
        const result = validateEmailCode(draft);
        setProblem(result.ok ? null : result.error);
        if (result.ok) onSubmit(result.value);
        else inputRef.current?.focus();
      }}
    >
      <fieldset disabled={disabled}>
        <legend className="sr-only">Emailed code</legend>
        <label
          htmlFor={`${id}-code`}
          className="block text-sm font-medium text-ink"
        >
          Code from the email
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
            setProblem(null);
          }}
          aria-required="true"
          aria-invalid={problem ? "true" : undefined}
          aria-describedby={problem ? `${id}-problem` : undefined}
          className={`mt-2 block min-h-12 w-full rounded-xl border bg-ivory px-4 py-2.5 text-center font-mono text-lg tracking-[0.22em] text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink disabled:cursor-not-allowed disabled:text-ink/65 ${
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
          Continue
        </button>
      </fieldset>
    </form>
  );
}
