"use client";

import { FileUp } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import {
  ERROR_BOX_CLASS,
  ICON_CLASS,
  LABEL_CLASS,
  NOTICE_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../transactions/transactions.styles";
import type {
  ImportAccount,
  ImportPreview,
  ImportRequest,
  ImportSource,
  Mapping,
  Problems,
} from "./csv-import.types";
import { Choice } from "./choice";
import { EarlierImports } from "./earlier-imports";
import { columnsOf, MatchColumns, type Suggested } from "./match-columns";
import { MAX_BYTES, readCsv, type CsvFile } from "./read-csv";
import { carryOver, readDecisions, type Decisions } from "./review";
import { count, money, ReviewRows } from "./review-rows";
import { suggest } from "./suggest";

type Step = "choose" | "columns" | "review" | "done";
type ChosenFile = {
  name: string;
  content: Uint8Array;
  csv: CsvFile;
  /** The account for which its columns were suggested, once they were. */
  matchedFor?: ImportAccount;
};
type Checked = {
  request: ImportRequest;
  preview: ImportPreview;
  decisions: Decisions;
  /** A confirmation was sent and its answer may be lost, so the rows may be added. */
  sent: boolean;
  /** Why it has to be checked again before it can be confirmed, if it does. */
  outdated: string | null;
};

const NO_MAPPING: Mapping = {
  date: "",
  format: "",
  merchant: "",
  layout: "one",
  amount: "",
  positive: "",
  out: "",
  in: "",
};
const DISABLED_CLASS =
  "disabled:cursor-not-allowed disabled:bg-soft disabled:text-muted";
/** What can be filled in for the owner. The sign needs their agreement. */
const FILLED = [
  "date",
  "format",
  "merchant",
  "layout",
  "amount",
  "out",
  "in",
] as const;
/** Those that say where the amounts are. */
const MONEY = ["layout", "amount", "out", "in"] as const;
const STEPS = { choose: 1, columns: 2, review: 3 };

function transactions(size: number) {
  return `${count(size)} ${size === 1 ? "transaction" : "transactions"}`;
}

/** What is still missing before the file can be checked. */
function missing(mapping: Mapping): Problems {
  const problems: Problems = {};
  const columns = columnsOf(mapping);
  for (const field of columns)
    if (!mapping[field]) problems[field] = "Choose a column.";
    else if (
      columns.some(
        (other) => other !== field && mapping[other] === mapping[field],
      )
    )
      problems[field] = "Use a different column for each.";
  if (!mapping.format) problems.format = "Choose a date format.";
  if (mapping.layout === "one" && !mapping.positive)
    problems.positive = "Choose money in or money out.";
  return problems;
}

function Totals({
  preview,
  layout,
}: {
  preview: ImportPreview;
  layout: Mapping["layout"];
}) {
  const { currency, money_in, money_out, rows } = preview;
  return (
    <div>
      <dl className="grid gap-x-10 gap-y-3 sm:w-fit sm:grid-cols-2">
        {(
          [
            ["Money in", money_in],
            ["Money out", money_out],
          ] as const
        ).map(([name, amount]) => (
          <div key={name}>
            <dt className="text-sm text-muted">{name}</dt>
            <dd className="text-3xl font-extrabold tracking-tight tabular-nums">
              {money(amount, currency)}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 max-w-prose text-sm leading-6 text-muted">
        In{" "}
        {rows.length === 1 ? "the one row" : `all ${count(rows.length)} rows`}{" "}
        that can be read, also those you skip. If these two look swapped, go
        back and{" "}
        {layout === "one"
          ? "change what an amount without a minus sign is"
          : "exchange the columns for money out and money in"}
        .
      </p>
    </div>
  );
}

/**
 * Takes a file from the owner's device through the API's check into one account.
 * Nothing is added before they confirm, and suggestions only fill in the form. See ADR 0014.
 */
export function CsvImport({
  accounts,
  allAccounts,
  initialAccount,
  source,
}: {
  /** Those that an import can go into. */
  accounts: readonly ImportAccount[];
  /** Also those that earlier imports went into. */
  allAccounts: readonly ImportAccount[];
  initialAccount: string | null;
  source: ImportSource;
}) {
  const [step, setStep] = useState<Step>("choose");
  const [file, setFile] = useState<ChosenFile | null>(null);
  const [accountId, setAccountId] = useState(
    accounts.some(({ id }) => id === initialAccount) ? initialAccount! : "",
  );
  const [mapping, setMapping] = useState(NO_MAPPING);
  const [suggested, setSuggested] = useState<Suggested>([]);
  const [attempted, setAttempted] = useState(false);
  const [refused, setRefused] = useState<Problems>({});
  const [checked, setChecked] = useState<Checked | null>(null);
  const [added, setAdded] = useState({ rows: 0, account: "" });
  const [notice, setNotice] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [task, setTask] = useState<"check" | "confirm" | "cancel" | null>(null);
  /** Accounts where a copy of a file may still wait, because an answer was lost. */
  const [mayWait, setMayWait] = useState<readonly string[]>([]);

  const running = useRef(false);
  const reading = useRef(0);
  const refusedColumn = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const form = useRef<HTMLFieldSetElement>(null);
  const shownStep = useRef(step);
  useEffect(() => {
    if (shownStep.current !== step) heading.current?.focus();
    shownStep.current = step;
  }, [step]);

  const account = accounts.find(({ id }) => id === accountId);
  const problems = attempted ? { ...refused, ...missing(mapping) } : refused;
  const review = checked && readDecisions(checked.preview, checked.decisions);
  const busy = task !== null;
  const deleted = mayWait.length
    ? "If a copy of the file is still waiting, it is deleted within 24 hours."
    : "The file was deleted.";

  function go(next: Step) {
    setNotice(null);
    setProblem(null);
    setAttempted(false);
    setRefused({});
    setStep(next);
  }

  /** One request at a time, also when a button is pressed twice at once. */
  async function run(
    name: "check" | "confirm" | "cancel",
    work: () => unknown,
  ) {
    if (running.current) return;
    running.current = true;
    setTask(name);
    setProblem(null);
    setNotice(null);
    try {
      await work();
    } finally {
      running.current = false;
      // The columns can take the focus only once they are enabled again.
      flushSync(() => setTask(null));
      if (refusedColumn.current) focusProblem();
      refusedColumn.current = false;
    }
  }

  async function choose(chosen: File | undefined) {
    if (!chosen) return;
    const mine = ++reading.current;
    // Until this one is read there is none, so that the last one is not used for it.
    setFile(null);
    let content = new Uint8Array();
    let csv: CsvFile | string;
    try {
      if (chosen.size <= MAX_BYTES)
        content = new Uint8Array(await chosen.arrayBuffer());
      csv = readCsv(
        chosen.size > MAX_BYTES ? new Uint8Array(MAX_BYTES + 1) : content,
      );
    } catch {
      csv = "This file could not be opened. Choose it again.";
    }
    // A file that was chosen later wins.
    if (mine !== reading.current) return;
    setNotice(null);
    if (typeof csv === "string") setProblem(`${chosen.name}: ${csv}`);
    else {
      setFile({ name: chosen.name, content, csv });
      setProblem(null);
    }
  }

  /** Fills in what the file makes clear, once for each file. */
  function matchColumns() {
    if (!file || !account) return;
    const last = file.matchedFor;
    if (last?.currency !== account.currency || last.kind !== account.kind) {
      const found = suggest(file.csv, account.currency);
      // One column is where the form starts anyway.
      const isFilled = (field: (typeof FILLED)[number]) =>
        found[field] !== NO_MAPPING[field];
      if (!last) {
        setMapping({ ...NO_MAPPING, ...found });
        setSuggested(FILLED.filter(isFilled));
      } else {
        // The amounts and the reason for a sign depend on these two, and nothing else.
        const isTheirs = MONEY.some(
          (field) =>
            mapping[field] !== NO_MAPPING[field] && !suggested.includes(field),
        );
        const { layout, amount, out, in: into } = isTheirs ? mapping : found;
        const amounts = { layout, amount, out, in: into };
        setMapping({ ...mapping, ...amounts, positive: "" });
        if (!isTheirs)
          setSuggested(
            FILLED.filter((field) =>
              field in amounts ? isFilled(field) : suggested.includes(field),
            ),
          );
      }
      setFile({ ...file, matchedFor: account });
    }
    go("columns");
  }

  function focusProblem() {
    form.current
      ?.querySelector<HTMLElement>('select[aria-invalid="true"]')
      ?.focus();
  }

  /** Sends the file, and keeps the decisions about rows that read the same as before. */
  async function check(request: ImportRequest, why?: string) {
    // A reason means that the last confirmation is known to have added nothing.
    if (!why && checked?.sent && (await settled(checked))) return;
    const result = await source.check(request);
    if (result.state === "refused") {
      if (result.unanswered) setMayWait((ids) => [...ids, request.accountId]);
      setProblem([why, result.problem].filter(Boolean).join(" ") || null);
      if (why)
        setChecked((last) => last && { ...last, sent: false, outdated: why });
      if (Object.keys(result.fields).length) {
        setStep("columns");
        setRefused(result.fields);
        refusedColumn.current = true;
      }
      return;
    }
    const { preview } = result;
    // Rows of a try without an answer could be among the duplicates now, so every
    // decision is asked for again after one.
    const same =
      !checked?.sent &&
      checked?.request.content === request.content &&
      checked.request.accountId === request.accountId &&
      JSON.stringify(checked.request.mapping) ===
        JSON.stringify(request.mapping);
    // The API replaces a waiting file of the same account only. One that a lost
    // confirmation may still add is left alone, so that nothing is undone unasked.
    const left =
      checked && checked.request.accountId !== request.accountId
        ? checked
        : null;
    const kept = left && (left.sent || !(await source.undo(left.preview.id)));
    flushSync(() => {
      setMayWait((ids) => [
        ...ids.filter((id) => id !== request.accountId),
        ...(kept ? [left.request.accountId] : []),
      ]);
      go("review");
      setChecked({
        request,
        preview,
        decisions: same
          ? carryOver(checked.preview, preview, checked.decisions)
          : {},
        sent: false,
        outdated: null,
      });
      if (why)
        setNotice(
          `${why} The file was checked again, and nothing was added this time. Look through its rows before you add them.`,
        );
    });
    if (why) heading.current?.focus();
  }

  function checkColumns() {
    if (!file || !account) return;
    if (Object.keys(missing(mapping)).length) {
      flushSync(() => setAttempted(true));
      return focusProblem();
    }
    void run("check", () =>
      check({
        accountId: account.id,
        fileName: file.name,
        content: file.content,
        mapping,
      }),
    );
  }

  async function confirm() {
    if (!checked || !review) return;
    if (checked.outdated) return check(checked.request, checked.outdated);
    setChecked({ ...checked, sent: true });
    const result = await source.confirm(checked.preview.id, review.choices);
    if (result.state === "changed") return check(checked.request, result.why);
    if (result.state === "unsure")
      return setProblem(
        "We could not confirm that the rows were added. Try again. Nothing is added twice.",
      );
    finish(checked, result);
  }

  function finish(
    { request }: Checked,
    { added: rows, earlier }: { added: number; earlier: boolean },
  ) {
    const { name } = accounts.find(({ id }) => id === request.accountId)!;
    setAdded({ rows, account: name });
    startOver();
    go("done");
    if (earlier)
      setNotice(
        "Your earlier try went through, with the choices you made then. If you don’t want these rows, undo the import below.",
      );
  }

  /**
   * Finds out what became of a confirmation without an answer, so that nothing is added
   * twice or undone by accident. True when there is nothing more to do.
   */
  async function settled(last: Checked) {
    const imports = await source.loadImports();
    if (!imports) {
      setProblem(
        "We still can’t tell if your rows were added. Try again in a moment.",
      );
      return true;
    }
    const found = imports.find(({ id }) => id === last.preview.id);
    if (!found || found.undone_at) return false;
    finish(last, { added: found.added, earlier: true });
    return true;
  }

  function startOver() {
    setChecked(null);
    setFile(null);
    setMapping(NO_MAPPING);
  }

  async function cancel() {
    if (!checked || (checked.sent && (await settled(checked)))) return;
    if (!(await source.undo(checked.preview.id)))
      return setProblem(
        "The file could not be deleted. Try again. If you leave now, it is deleted within 24 hours.",
      );
    startOver();
    go("choose");
    // Nothing more is known about another account than what the list below shows.
    const { name } = accounts.find(
      ({ id }) => id === checked.request.accountId,
    )!;
    setNotice(`Cancelled. Nothing was added to ${name}. ${deleted}`);
  }

  const back = (to: Step) => (
    <button
      type="button"
      aria-disabled={busy || undefined}
      onClick={() => !busy && go(to)}
      className={SECONDARY_BUTTON_CLASS}
    >
      Back
    </button>
  );

  return (
    <div className="grid grid-cols-1 gap-4 wrap-anywhere">
      <section className={TILE_CLASS} aria-labelledby="import-step">
        {step === "choose" && (
          <span aria-hidden="true" className={`${ICON_CLASS} mb-4`}>
            <FileUp size={20} />
          </span>
        )}
        {step !== "done" && (
          <p className="text-sm text-muted">Step {STEPS[step]} of 3</p>
        )}
        <h2
          id="import-step"
          ref={heading}
          tabIndex={-1}
          className="w-fit rounded-lg text-2xl font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
        >
          {
            {
              choose: "Choose a file and account",
              columns: "Match the columns",
              review: "Review the rows",
              done: `${transactions(added.rows)} added`,
            }[step]
          }
        </h2>
        {(step === "columns" || step === "review") && (
          <p className="mt-1 text-muted">
            {(step === "review" ? checked?.request.fileName : file?.name) ?? ""}{" "}
            into {account?.name}
          </p>
        )}
        <p
          role="status"
          className={
            !notice
              ? "sr-only"
              : step === "review"
                ? `${NOTICE_BOX_CLASS} mt-4`
                : "mt-4 rounded-2xl border border-action px-4 py-3 text-sm leading-6"
          }
        >
          {notice}
        </p>
        {problem && (
          <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
            {problem}
          </p>
        )}

        {step === "choose" && (
          <>
            <div className="mt-5 grid gap-5 sm:grid-cols-2">
              <div className="min-w-0">
                <p className={LABEL_CLASS} id="import-file-label">
                  CSV file
                </p>
                <div className="relative mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
                  <input
                    type="file"
                    id="import-file"
                    accept=".csv,text/csv"
                    aria-labelledby="import-file-label"
                    aria-describedby="import-file-name"
                    className="peer sr-only"
                    onChange={({ target }) => {
                      void choose(target.files?.[0]);
                      // So that the same file can be chosen again after a correction.
                      target.value = "";
                    }}
                  />
                  <label
                    htmlFor="import-file"
                    className={`${SECONDARY_BUTTON_CLASS} peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-ink`}
                  >
                    {file ? "Choose another file" : "Choose a file"}
                  </label>
                  <span id="import-file-name" className="min-w-0 text-sm">
                    {file?.name ?? "None chosen"}
                  </span>
                </div>
              </div>
              <Choice
                label="Account"
                value={accountId}
                options={accounts.map(({ id, name }) => ({
                  value: id,
                  label: name,
                }))}
                hint="Only accounts that you keep by hand take uploads."
                onChange={setAccountId}
              />
            </div>
            <p className="mt-5 max-w-prose text-sm leading-6 text-muted">
              Nothing is sent until you have matched the columns. The file is
              then kept only while you review it. It is deleted as soon as you
              confirm or cancel, and after 24 hours at the latest.
            </p>
            <button
              type="button"
              disabled={!file || !account}
              onClick={matchColumns}
              className={`${PRIMARY_BUTTON_CLASS} ${DISABLED_CLASS} mt-5`}
            >
              Continue
            </button>
          </>
        )}

        {step === "columns" && file && (
          <>
            <fieldset
              ref={form}
              disabled={busy}
              className="mt-4 min-w-0 space-y-5"
            >
              <legend className="sr-only">Columns</legend>
              <MatchColumns
                file={file.csv}
                account={account!}
                mapping={mapping}
                suggested={suggested}
                problems={problems}
                onChange={(field, next, filled) => {
                  setMapping(next);
                  setSuggested(filled);
                  setRefused({ ...refused, [field]: undefined });
                }}
              />
            </fieldset>
            <div className="mt-6 flex flex-wrap gap-2">
              {back("choose")}
              <button
                type="button"
                aria-disabled={busy || undefined}
                onClick={checkColumns}
                className={PRIMARY_BUTTON_CLASS}
              >
                {task === "check" ? "Checking…" : "Check the file"}
              </button>
            </div>
          </>
        )}

        {step === "review" && checked && review && (
          <>
            <div className="mt-5">
              <Totals
                preview={checked.preview}
                layout={checked.request.mapping.layout}
              />
            </div>
            <fieldset disabled={busy} className="mt-6 min-w-0">
              <legend className="sr-only">Rows</legend>
              <ReviewRows
                preview={checked.preview}
                decisions={checked.decisions}
                onChange={(decisions) => setChecked({ ...checked, decisions })}
              />
            </fieldset>
            <p role="status" className="mt-6 font-medium">
              {review.left > 0
                ? `${count(review.left)} ${review.left === 1 ? "row" : "rows"} left to decide.`
                : review.adding > 0
                  ? `Nothing left to decide. ${count(review.choices.skip_lines.length)} skipped.`
                  : "Every row is skipped, so there is nothing to add."}
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              {back("columns")}
              <button
                type="button"
                aria-disabled={busy || undefined}
                onClick={() => void run("cancel", cancel)}
                className={SECONDARY_BUTTON_CLASS}
              >
                {task === "cancel" ? "Cancelling…" : "Cancel"}
              </button>
              <button
                type="button"
                disabled={
                  !checked.outdated && (review.left > 0 || !review.adding)
                }
                aria-disabled={busy || undefined}
                onClick={() => void run("confirm", confirm)}
                className={`${PRIMARY_BUTTON_CLASS} ${DISABLED_CLASS}`}
              >
                {checked.outdated
                  ? "Check the file again"
                  : task === "confirm"
                    ? "Adding…"
                    : `Add ${transactions(review.adding)}`}
              </button>
            </div>
          </>
        )}

        {step === "done" && (
          <>
            <ul className="mt-4 max-w-prose list-disc space-y-1 pl-5 leading-7">
              <li>
                They are in {added.account}. Its balance stays as it is, because
                you keep that by hand on{" "}
                <Link
                  href="/overview#accounts"
                  className="font-semibold underline"
                >
                  Accounts
                </Link>
                .
              </li>
              <li>
                Money in counts as income only once you give it a category.
              </li>
              <li>{deleted}</li>
            </ul>
            <div className="mt-6 flex flex-wrap gap-2">
              <Link href="/transactions" className={PRIMARY_BUTTON_CLASS}>
                See your transactions
              </Link>
              <button
                type="button"
                onClick={() => go("choose")}
                className={SECONDARY_BUTTON_CLASS}
              >
                Import another file
              </button>
            </div>
          </>
        )}
      </section>
      {/* Not beside a review, whose duplicates an undo would change. */}
      {(step === "choose" || step === "done") && (
        <EarlierImports source={source} accounts={allAccounts} />
      )}
    </div>
  );
}
