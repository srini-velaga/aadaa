"use client";

import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import {
  fields,
  mappingErrors,
  reviewRows,
  selection,
  type Decisions,
  type Mapping,
  type Row,
  type SampleFile,
  type Transaction,
} from "./csv-import.validation";

const steps = [
  "Choose a file and account",
  "Map columns",
  "Review rows",
  "Confirm import",
  "Import complete",
];
const blank: Mapping = {
  Date: "",
  Amount: "",
  Merchant: "",
  format: "",
  direction: "",
};
const primary =
  "rounded-full bg-action px-5 py-3 font-semibold text-white disabled:bg-soft disabled:text-muted";
const select =
  "mt-2 block w-full rounded-xl border border-muted bg-white p-3 font-normal";

function Choice({
  label,
  value,
  options,
  error,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  error?: string;
  onChange: (value: string) => void;
}) {
  const id = "csv-" + label.replaceAll(" ", "-");
  return (
    <div>
      <label className="font-semibold" htmlFor={id}>
        {label}
      </label>
      <select
        className={select}
        id={id}
        value={value}
        aria-invalid={!!error}
        aria-describedby={error ? id + "-error" : undefined}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">Choose…</option>
        {options.map((option) => (
          <option key={option}>{option}</option>
        ))}
      </select>
      {error && (
        <p id={id + "-error"} className="mt-2 text-sm text-error">
          {error}
        </p>
      )}
    </div>
  );
}

function details(row: Transaction) {
  return [
    row.merchant || "Missing merchant",
    row.date || "Missing date",
    row.amount
      ? (/^\d+(\.\d+)?$/.test(row.amount) && /[1-9]/.test(row.amount)
          ? "+"
          : "") +
        row.amount +
        " USD"
      : "Missing amount",
  ].join(" · ");
}

function Review({
  rows,
  decisions,
  reviewAgain,
  onChange,
}: {
  rows: Row[];
  decisions: Decisions;
  reviewAgain: number[];
  onChange: (next: Decisions) => void;
}) {
  return (
    <ul className="divide-y divide-ink/10">
      {rows.map((row) => {
        const { line, error, duplicate } = row;
        return (
          <li key={line} className="space-y-2 py-4">
            <p className="font-semibold">Line {line}</p>
            <p className="tabular-nums">{details(row)}</p>
            {error ? (
              <div className="rounded-xl bg-danger p-3">
                <p className="font-semibold text-error">Rejected · {error}</p>
                <label className="flex items-center gap-2 py-2">
                  <input
                    type="checkbox"
                    checked={decisions[line] === "skip"}
                    onChange={(e) => {
                      const next = { ...decisions };
                      if (e.target.checked) next[line] = "skip";
                      else delete next[line];
                      onChange(next);
                    }}
                  />
                  Skip line {line}
                </label>
              </div>
            ) : duplicate || row.earlierLine || reviewAgain.includes(line) ? (
              <div
                role="group"
                aria-labelledby={`match-${line}`}
                className="min-w-0 rounded-xl bg-caution p-3"
              >
                <p id={`match-${line}`} className="font-semibold text-warning">
                  {reviewAgain.includes(line)
                    ? "Match removed from"
                    : "Possible duplicate on"}{" "}
                  line {line}
                </p>
                {duplicate && (
                  <p>Existing transaction · {details(duplicate)}</p>
                )}
                {row.earlierLine && (
                  <p>Matches line {row.earlierLine} in this file.</p>
                )}
                {reviewAgain.includes(line) && (
                  <p>The matching import was undone. Decide again.</p>
                )}
                <div className="mt-2 flex flex-wrap gap-x-5">
                  {(["import", "skip"] as const).map((value) => (
                    <label key={value} className="flex items-center gap-2 py-2">
                      <input
                        type="radio"
                        name={"line-" + line}
                        checked={decisions[line] === value}
                        onChange={() =>
                          onChange({ ...decisions, [line]: value })
                        }
                      />
                      {value === "import" ? "Import anyway" : "Skip"}
                    </label>
                  ))}
                </div>
              </div>
            ) : (
              <p className="text-sm text-action">Ready to import</p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

type Props = {
  files: SampleFile[];
  accounts: { name: string; existing: Transaction[] }[];
  onImport: (file: string, account: string, rows: Row[]) => Promise<void>;
};

export function CsvImport({ files, accounts, onImport }: Props) {
  const [step, setStep] = useState(0);
  const [filename, setFilename] = useState("");
  const [account, setAccount] = useState("");
  const [mapping, setMapping] = useState(blank);
  const [decisions, setDecisions] = useState<Decisions>({});
  const [reviewAgain, setReviewAgain] = useState<number[]>([]);
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const submitting = useRef(false);
  const [failed, setFailed] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const previous = useRef(step);
  useEffect(() => {
    if (previous.current !== step) heading.current?.focus();
    previous.current = step;
  }, [step]);

  const file = files.find((item) => item.name === filename);
  const target = accounts.find((item) => item.name === account);
  const [attempted, setAttempted] = useState(false);
  const issues = mappingErrors(mapping);
  const mapped = Object.keys(issues).length === 0;
  const errors = attempted ? issues : {};
  const rows =
    file && target && mapped ? reviewRows(file, mapping, target.existing) : [];
  // Undo can remove the match behind a decision, even on the confirm step.
  const lost = rows.filter(
    (row) =>
      decisions[row.line] &&
      !row.error &&
      !row.duplicate &&
      !row.earlierLine &&
      !reviewAgain.includes(row.line),
  );
  if (step < 4 && lost.length) {
    const next = { ...decisions };
    for (const row of lost) delete next[row.line];
    setDecisions(next);
    setReviewAgain([...reviewAgain, ...lost.map((row) => row.line)]);
    setNotice(
      "The matching batch was undone. Decisions for affected rows were cleared.",
    );
    if (step === 3) {
      setStep(2);
      setFailed(false);
    }
  }
  const added = selection(rows, decisions, reviewAgain);
  function changeSource() {
    setReviewAgain([]);
    if (Object.keys(decisions).length) {
      setDecisions({});
      setNotice("Row decisions cleared. Review the rows again.");
    }
  }
  function go(next: number) {
    setAttempted(false);
    setNotice("");
    setFailed(false);
    setStep(next);
  }
  async function submit() {
    if (submitting.current || !added?.length) return;
    submitting.current = true;
    setPending(true);
    setFailed(false);
    try {
      await onImport(filename, account, added);
      go(4);
    } catch {
      setFailed(true);
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  return (
    <section className="space-y-5 rounded-3xl border border-ink/10 bg-white p-5 wrap-anywhere sm:p-8">
      <div>
        <p className="mb-2 text-sm font-semibold text-muted">
          {step < 4 ? `Step ${step + 1} of 4` : "Done"}
        </p>
        <h2
          className="font-semibold text-2xl"
          ref={heading}
          tabIndex={-1}
          aria-live="polite"
          aria-atomic="true"
        >
          {steps[step]}
        </h2>
        {step > 0 && (
          <p className="mt-2 text-muted">
            {filename} · {account}
          </p>
        )}
      </div>
      <p role="status" className="text-warning empty:hidden">
        {notice}
      </p>
      {step === 0 && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Choice
            label="Synthetic file"
            options={files.map((f) => f.name)}
            value={filename}
            onChange={(value) => {
              changeSource();
              setFilename(value);
              setMapping(blank);
            }}
          />
          <Choice
            label="Manual account"
            options={accounts.map((a) => a.name)}
            value={account}
            onChange={(value) => {
              changeSource();
              setAccount(value);
            }}
          />
        </div>
      )}
      {step === 1 && file && (
        <>
          <p>
            Choose one column per field. The first row contains the column
            names. The first data row shows{" "}
            {file.rows.length
              ? file.columns.map((column) => file.rows[0][column]).join(" · ")
              : "no values"}
            .
          </p>
          <div className="grid gap-4 sm:grid-cols-3">
            {fields.map((field) => (
              <Choice
                key={field}
                label={field}
                options={file.columns}
                value={mapping[field]}
                error={errors[field]}
                onChange={(value) => {
                  changeSource();
                  setMapping({ ...mapping, [field]: value });
                }}
              />
            ))}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Choice
              label="Date format"
              options={["YYYY-MM-DD", "MM/DD/YYYY", "MM/DD/YY"]}
              value={mapping.format}
              error={errors.format}
              onChange={(format) => {
                changeSource();
                setMapping({ ...mapping, format });
              }}
            />
            <Choice
              label="Amounts without a minus sign mean"
              options={["Money in", "Money out"]}
              value={mapping.direction}
              error={errors.direction}
              onChange={(direction) => {
                changeSource();
                setMapping({ ...mapping, direction });
              }}
            />
          </div>
        </>
      )}
      {step === 2 && (
        <>
          <Review
            reviewAgain={reviewAgain}
            rows={rows}
            decisions={decisions}
            onChange={setDecisions}
          />
          <p role="status">
            {!rows.length
              ? "No rows to import. Choose another file."
              : !added
                ? "Skip rejected rows and decide on each flagged row."
                : !added.length
                  ? "All rows skipped. There’s nothing to import."
                  : "Ready to confirm."}
          </p>
        </>
      )}
      {step === 3 && (
        <>
          <p className="rounded-xl bg-soft p-4">
            Rows to add: {added?.length} · Rows to skip:{" "}
            {rows.length - (added?.length ?? 0)}
          </p>
          {failed && (
            <p role="alert" className="text-error">
              Import failed. No rows were added. Try again.
            </p>
          )}
        </>
      )}
      <div className="flex flex-wrap items-center gap-5">
        {step > 0 && step < 4 && (
          <button
            className="p-2 text-action underline"
            disabled={pending}
            onClick={() => go(step - 1)}
          >
            Back
          </button>
        )}
        {step < 3 && (
          <button
            className={primary}
            disabled={
              step === 0 ? !file || !target : step === 2 && !added?.length
            }
            onClick={(event) => {
              if (step === 1 && !mapped) {
                flushSync(() => setAttempted(true));
                event.currentTarget
                  .closest("section")
                  ?.querySelector<HTMLSelectElement>(
                    'select[aria-invalid="true"]',
                  )
                  ?.focus();
                return;
              }
              go(step + 1);
            }}
          >
            Continue
          </button>
        )}
        {step === 3 && (
          <button className={primary} disabled={pending} onClick={submit}>
            {pending ? "Importing…" : failed ? "Try again" : "Confirm import"}
          </button>
        )}
        {step === 4 && (
          <button
            className={primary}
            onClick={() => {
              setReviewAgain([]);
              setFilename("");
              setAccount("");
              setMapping(blank);
              setDecisions({});
              go(0);
            }}
          >
            Import another file
          </button>
        )}
      </div>
    </section>
  );
}
