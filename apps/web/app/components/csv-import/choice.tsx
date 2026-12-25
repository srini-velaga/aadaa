import { useId, type ReactNode } from "react";
import { INPUT_CLASS, LABEL_CLASS } from "../transactions/transactions.styles";

/** A labelled select, with what helps to choose and what is wrong with the choice. */
export function Choice({
  label,
  value,
  options,
  suggested,
  settled,
  hint,
  problem,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly { value: string; label: string }[];
  /** Whether the page filled it in. */
  suggested?: boolean;
  /** Whether it always has a value, so that there is no empty option. */
  settled?: boolean;
  hint?: ReactNode;
  problem?: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const described = [
    suggested && `${id}-suggested`,
    hint && `${id}-hint`,
    problem && `${id}-problem`,
  ];
  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center gap-x-2">
        <label className={LABEL_CLASS} htmlFor={id}>
          {label}
        </label>
        {suggested && (
          <span
            id={`${id}-suggested`}
            className="rounded-full bg-mint px-2 text-xs leading-5 font-medium"
          >
            Suggested
          </span>
        )}
      </div>
      <select
        id={id}
        value={value}
        aria-invalid={!!problem}
        aria-describedby={described.filter(Boolean).join(" ") || undefined}
        onChange={({ target }) => onChange(target.value)}
        className={INPUT_CLASS}
      >
        {!settled && <option value="">Choose…</option>}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 text-sm text-muted">
          {hint}
        </p>
      )}
      {problem && (
        <p id={`${id}-problem`} className="mt-1.5 text-sm text-error">
          {problem}
        </p>
      )}
    </div>
  );
}
