import { useId } from "react";
import { LABEL_CLASS } from "./transactions.styles";

/** One choice out of a few short ones, all in view. */
export function Pills<Id extends string>({
  legend,
  options,
  value,
  disabled,
  onChange,
}: {
  legend: string;
  options: readonly { id: Id; label: string }[];
  value: Id;
  disabled: boolean;
  onChange: (id: Id) => void;
}) {
  const name = useId();
  return (
    <fieldset disabled={disabled} className="mt-5">
      <legend className={LABEL_CLASS}>{legend}</legend>
      <div className="mt-1.5 flex flex-wrap gap-2">
        {options.map((option) => (
          <label
            key={option.id}
            className="inline-flex min-h-11 cursor-pointer items-center rounded-full border border-muted bg-white px-4 text-sm font-medium text-ink hover:bg-soft has-checked:border-ink has-checked:bg-ink has-checked:text-white has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink has-disabled:cursor-progress forced-colors:has-checked:outline-2"
          >
            <input
              type="radio"
              name={name}
              checked={value === option.id}
              onChange={() => onChange(option.id)}
              className="sr-only"
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
