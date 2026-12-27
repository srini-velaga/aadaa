import { useEffect, useId, useRef } from "react";
import { Pills } from "./pills";
import { INPUT_CLASS, LABEL_CLASS } from "./transactions.styles";
import type { CountsAs, NewCategory } from "./transactions.types";

const MAX_NAME = 40;

const EFFECTS = [
  { id: "spending", label: "Spending" },
  { id: "income", label: "Income" },
  { id: "not_counted", label: "Not counted" },
] as const;

export const effectName = (countsAs: CountsAs) =>
  EFFECTS.find(({ id }) => id === countsAs)?.label;

/** All there is to an own category. Its color and icon come by themselves. */
export function CategoryFields({
  value,
  disabled,
  onChange,
}: {
  value: NewCategory;
  disabled: boolean;
  onChange: (value: NewCategory) => void;
}) {
  const id = useId();
  const nameRef = useRef<HTMLInputElement>(null);
  useEffect(() => nameRef.current?.focus(), []);
  return (
    <>
      <label htmlFor={id} className={`${LABEL_CLASS} mt-5 first:mt-0`}>
        Name
      </label>
      <input
        ref={nameRef}
        id={id}
        type="text"
        value={value.name}
        maxLength={MAX_NAME}
        disabled={disabled}
        autoComplete="off"
        onChange={(event) => onChange({ ...value, name: event.target.value })}
        className={INPUT_CLASS}
      />
      <Pills
        legend="Counts as"
        options={EFFECTS}
        value={value.countsAs}
        disabled={disabled}
        onChange={(countsAs) => onChange({ ...value, countsAs })}
      />
    </>
  );
}
