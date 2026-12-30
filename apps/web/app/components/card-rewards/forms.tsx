import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import {
  INPUT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import { FIELD_ERROR_CLASS } from "../manual-accounts/styles";
import {
  fee,
  labels,
  search,
  validate,
  type Category,
  type Entry,
  type Product,
} from "./model";

export const pill =
  "inline-flex min-h-11 max-w-full items-center justify-center gap-2 rounded-full px-4 py-2 font-semibold focus-visible:outline-2 focus-visible:outline-offset-2";
const panel = "mt-3 min-w-0 rounded-[1.25rem] bg-page p-4";
type Controls = { busy: boolean; error: string; cancel: () => void };
function Cancel({ busy, cancel }: Controls) {
  return (
    <button
      type="button"
      className={pill + " bg-white"}
      aria-disabled={busy}
      onClick={cancel}
    >
      Cancel
    </button>
  );
}
const categories = Object.keys(labels) as Category[];
export function AddCategory({
  initial,
  unit,
  submit,
  ...controls
}: Controls & {
  initial: Partial<Entry>;
  unit: string;
  submit: (entry: Entry) => void;
}) {
  const { busy, error, cancel } = controls;
  const [chosen, choose] = useState<Category[]>([]);
  const [more, expand] = useState(false);
  const [errors, setErrors] = useState<ReturnType<typeof validate>>({});
  const form = useRef<HTMLFormElement>(null);
  const prefix = useId();
  useEffect(() => {
    const first = form.current?.querySelector("button");
    first?.focus();
    first?.scrollIntoView({ block: "nearest" });
  }, []);
  useLayoutEffect(() => {
    form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [errors]);
  useLayoutEffect(() => {
    if (more) form.current?.querySelectorAll("button")[7]?.focus();
  }, [more]);
  function field(key: keyof Entry) {
    return {
      "aria-invalid": !!errors[key],
      "aria-describedby": errors[key] ? prefix + key : undefined,
    };
  }
  function warning(key: keyof Entry) {
    return (
      errors[key] && (
        <p id={prefix + key} className={FIELD_ERROR_CLASS}>
          {errors[key]}
        </p>
      )
    );
  }
  return (
    <form
      className={panel}
      aria-label="Add a category"
      ref={form}
      aria-busy={busy}
      noValidate
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        // The sheet around it stays open.
        e.preventDefault();
        cancel();
      }}
      onSubmit={(e) => {
        e.preventDefault();
        if (busy) return;
        const data = new FormData(e.currentTarget);
        const entry = {
          categories: chosen,
          rate: String(data.get("rate")).trim(),
          starts_on: String(data.get("starts_on")) || null,
          ends_on: String(data.get("ends_on")) || null,
        };
        const problems = validate(entry);
        for (const key of ["starts_on", "ends_on"] as const) {
          if (
            e.currentTarget.querySelector<HTMLInputElement>(
              '[name="' + key + '"]',
            )?.validity.badInput
          )
            problems[key] = "Choose a valid day.";
        }
        setErrors(problems);
        if (!Object.keys(problems).length) submit(entry);
      }}
    >
      <div className="flex flex-wrap gap-2">
        {categories.slice(0, more ? undefined : 7).map((key) => {
          const selected = chosen.includes(key);
          return (
            <button
              key={key}
              type="button"
              aria-pressed={selected}
              {...field("categories")}
              aria-disabled={busy}
              className={
                pill +
                (selected ? " bg-mint ring-1 ring-ink ring-inset" : " bg-white")
              }
              onClick={() => {
                if (!busy)
                  choose(
                    selected
                      ? chosen.filter((c) => c !== key)
                      : [...chosen, key],
                  );
              }}
            >
              {labels[key]}
            </button>
          );
        })}
        {!more && (
          <button
            className={pill + " bg-white"}
            type="button"
            onClick={() => expand(true)}
          >
            More
          </button>
        )}
      </div>
      {warning("categories")}
      <label className={LABEL_CLASS + " mt-4"} htmlFor={prefix}>
        Rate
      </label>
      <div className="relative">
        <input
          id={prefix}
          name="rate"
          inputMode="decimal"
          readOnly={busy}
          className={INPUT_CLASS + " pr-10!"}
          defaultValue={initial.rate}
          {...field("rate")}
        />
        <span className="absolute inset-y-0 right-3 flex items-center text-sm text-muted">
          {unit}
        </span>
      </div>
      {warning("rate")}
      <div className="mt-3 flex flex-wrap gap-3">
        {(["starts_on", "ends_on"] as const).map((key) => (
          <div className="min-w-0 flex-1 basis-[7.75rem]" key={key}>
            <label className={LABEL_CLASS} htmlFor={prefix + "-" + key}>
              {key === "starts_on" ? "From" : "Until"}
            </label>
            <input
              type="date"
              id={prefix + "-" + key}
              name={key}
              className={INPUT_CLASS + " px-2!"}
              readOnly={busy}
              defaultValue={initial[key] ?? ""}
              {...field(key)}
            />
            {warning(key)}
          </div>
        ))}
      </div>
      {error && (
        <p role="alert" className={FIELD_ERROR_CLASS}>
          {error}
        </p>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <button className={PRIMARY_BUTTON_CLASS} aria-disabled={busy}>
          Add
        </button>
        <Cancel {...controls} />
      </div>
    </form>
  );
}

const credit =
  "inline-flex min-h-11 items-center underline underline-offset-4 focus-visible:outline-2";
export function PickCard({
  products,
  choose,
  ...controls
}: Controls & {
  products: () => Promise<Product[] | null>;
  choose: (id: string) => void;
}) {
  const { busy, error, cancel } = controls;
  const [list, show] = useState<Product[] | null>();
  const [attempt, retry] = useState(0);
  const [query, type] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    input.current?.focus();
    let current = true;
    void products().then((found) => {
      if (current) show(found);
    });
    return () => {
      current = false;
    };
  }, [products, attempt]);
  const { matches, count } = search(list ?? [], query);
  return (
    <div
      className={panel}
      aria-busy={busy}
      onKeyDown={(e) => {
        if (e.key !== "Escape") return;
        // The sheet around it stays open.
        e.preventDefault();
        cancel();
      }}
    >
      <label className={LABEL_CLASS}>
        Which card is this?
        <input
          className={INPUT_CLASS}
          ref={input}
          type="search"
          placeholder="Search by name"
          value={query}
          readOnly={busy}
          onChange={(e) => type(e.target.value)}
        />
      </label>
      <div className="my-3">
        {list === undefined ? (
          <p role="status">Loading cards…</p>
        ) : !list ? (
          <div>
            <p role="alert">Cards could not be loaded.</p>
            <button
              className={pill + " bg-white"}
              onClick={() => {
                show(undefined);
                retry((n) => n + 1);
              }}
            >
              Try again
            </button>
          </div>
        ) : (
          <>
            {matches.map((p) => (
              <button
                key={p.id}
                aria-disabled={busy}
                onClick={() => choose(p.id)}
                className="flex min-h-12 w-full flex-wrap items-center justify-between gap-x-2 rounded-xl px-3 py-1 text-left hover:bg-white"
              >
                <span className="min-w-0 flex-1 basis-28 font-semibold">
                  {p.name}
                  <span className="block text-sm font-normal text-muted">
                    {p.issuer}
                  </span>
                </span>
                <span className="text-sm text-muted">{fee(p.annual_fee)}</span>
              </button>
            ))}
            <p
              aria-live="polite"
              className={count && count <= 8 ? "sr-only" : "text-sm text-muted"}
            >
              {query.trim() &&
                (count > 8
                  ? "8 of " + count
                  : count
                    ? count + (count === 1 ? " match" : " matches")
                    : "No card found.")}
            </p>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className={FIELD_ERROR_CLASS}>
          {error}
        </p>
      )}
      <Cancel {...controls} />
      <p className="mt-1 text-xs text-muted">
        Card data:{" "}
        <a
          className={credit}
          href="https://github.com/thedavidweng/opencard-db"
        >
          OpenCard DB
        </a>
        ,{" "}
        <a
          className={credit}
          href="https://creativecommons.org/licenses/by/4.0/"
        >
          CC BY 4.0
        </a>
      </p>
    </div>
  );
}
