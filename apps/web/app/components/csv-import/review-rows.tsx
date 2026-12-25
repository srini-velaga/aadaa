import { useId, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import {
  formatTransactionAmount,
  formatTransactionDate,
} from "../transactions/transactions.format";
import { SECONDARY_BUTTON_CLASS } from "../transactions/transactions.styles";
import type { ImportPreview } from "./csv-import.types";
import {
  sortRows,
  type Decision,
  type Decisions,
  type PreviewRow,
} from "./review";

const FIRST = 25;
const MORE = 100;
const STRAY_QUOTE =
  "A stray quote can also swallow other rows, so compare these lines with your file.";
const CHOICE_CLASS =
  "flex min-h-11 cursor-pointer items-center gap-2 font-medium";
const BOX_CLASS =
  "size-5 accent-action focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

export const count = (rows: number) => rows.toLocaleString("en-US");

export const money = (amount: string, currency: string) =>
  formatTransactionAmount(amount, currency) ?? `${amount} ${currency}`;

const lines = ({ line, last_line }: { line: number; last_line: number }) =>
  line === last_line ? `Line ${line}` : `Lines ${line} to ${last_line}`;

/** Draws a long list in parts, because a file can have thousands of rows. */
function LongList<Row extends { line: number }>({
  rows,
  children,
}: {
  rows: readonly Row[];
  children: (row: Row) => ReactNode;
}) {
  const [shown, setShown] = useState(FIRST);
  const list = useRef<HTMLUListElement>(null);
  const next = Math.min(MORE, rows.length - shown);
  return (
    <>
      <ul ref={list} className="-mb-2 divide-y divide-ink/10">
        {rows.slice(0, shown).map((row) => (
          <li
            key={row.line}
            tabIndex={-1}
            className="py-3 focus-visible:outline-2 focus-visible:outline-ink"
          >
            {children(row)}
          </li>
        ))}
      </ul>
      {next > 0 && (
        <button
          type="button"
          className={`${SECONDARY_BUTTON_CLASS} mt-5`}
          onClick={() => {
            flushSync(() => setShown(shown + next));
            // The button moves away or goes, so go on with the first new row.
            const row = list.current?.children[shown];
            if (row instanceof HTMLElement) row.focus();
          }}
        >
          Show {count(next)} more
          {next < rows.length - shown && ` of ${count(rows.length - shown)}`}
        </button>
      )}
    </>
  );
}

function Group({
  one,
  many,
  size,
  explanation,
  actions,
  children,
}: {
  one: string;
  many: string;
  size: number;
  explanation: string;
  /** What can be done with all of them at once. */
  actions: { label: string; onClick: () => void }[];
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="rounded-2xl bg-page p-4 sm:p-5">
      <h3 id={id} className="text-lg font-bold">
        {count(size)} {size === 1 ? one : many}
      </h3>
      <p className="mt-1 max-w-prose text-sm leading-6">{explanation}</p>
      {size > 1 && (
        <div className="mt-3 flex flex-wrap gap-2">
          {actions.map(({ label, onClick }) => (
            <button
              key={label}
              type="button"
              onClick={onClick}
              className={SECONDARY_BUTTON_CLASS}
            >
              {/* One text, because a gap would be lost between two. */}
              <span>
                {label} all {count(size)}
                <span className="sr-only"> {many}</span>
              </span>
            </button>
          ))}
        </div>
      )}
      <div className="mt-2">{children}</div>
    </section>
  );
}

function RowText({
  row,
  currency,
  id,
}: {
  row: PreviewRow;
  currency: string;
  id?: string;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <p id={id && `${id}-name`} className="font-semibold">
          {row.merchant ?? "Unknown merchant"}
        </p>
        <p className="text-sm">
          <time dateTime={row.posted_on}>
            {formatTransactionDate(row.posted_on)}
          </time>
          {" · "}
          <span id={id && `${id}-lines`}>{lines(row)}</span>
        </p>
      </div>
      <p className="shrink-0 font-semibold tabular-nums">
        {money(row.amount, currency)}
      </p>
    </div>
  );
}

function OpenRow({
  row,
  currency,
  decision,
  onDecide,
}: {
  row: PreviewRow;
  currency: string;
  decision: Decision | undefined;
  onDecide: (decision: Decision) => void;
}) {
  const id = useId();
  const same = row.possible_duplicate;
  return (
    <div role="group" aria-labelledby={`${id}-name ${id}-lines`}>
      <RowText row={row} currency={currency} id={id} />
      {same && (
        <p className="mt-1 text-sm">
          {same.line === null
            ? `Already saved: ${same.merchant ?? "Unknown merchant"}, with the same date and amount.`
            : `The same as line ${same.line} of this file.`}
        </p>
      )}
      {same && row.last_line !== row.line && (
        <p className="mt-1 text-sm">
          It is spread over several lines. {STRAY_QUOTE}
        </p>
      )}
      <div className="flex gap-6">
        {(["keep", "skip"] as const).map((value) => (
          <label key={value} className={CHOICE_CLASS}>
            <input
              type="radio"
              name={id}
              checked={decision === value}
              onChange={() => onDecide(value)}
              className={BOX_CLASS}
            />
            {value === "keep" ? "Add" : "Skip"}
          </label>
        ))}
      </div>
    </div>
  );
}

/** Every row of a checked file. Those that need a decision come first. */
export function ReviewRows({
  preview,
  decisions,
  onChange,
}: {
  preview: ImportPreview;
  decisions: Decisions;
  onChange: (decisions: Decisions) => void;
}) {
  const { currency, rejected } = preview;
  const { duplicates, joined, ready } = sortRows(preview);

  function decideAll(rows: readonly { line: number }[], decision: Decision) {
    const all = rows.map(({ line }) => [line, decision]);
    onChange({ ...decisions, ...Object.fromEntries(all) });
  }
  const both = (rows: readonly PreviewRow[]) => [
    { label: "Add", onClick: () => decideAll(rows, "keep") },
    { label: "Skip", onClick: () => decideAll(rows, "skip") },
  ];
  const openRows = (rows: readonly PreviewRow[]) => (
    <LongList rows={rows}>
      {(row) => (
        <OpenRow
          row={row}
          currency={currency}
          decision={decisions[row.line]}
          onDecide={(decision) =>
            onChange({ ...decisions, [row.line]: decision })
          }
        />
      )}
    </LongList>
  );

  return (
    <div className="space-y-4">
      {rejected.length > 0 && (
        <Group
          one="row that can’t be read"
          many="rows that can’t be read"
          size={rejected.length}
          explanation="These can’t be added. Skip them, or cancel, correct them in the file and upload it again."
          actions={[
            { label: "Skip", onClick: () => decideAll(rejected, "skip") },
          ]}
        >
          <LongList rows={rejected}>
            {(row) => (
              <>
                <p className="font-semibold">{lines(row)}</p>
                {row.reasons.map((reason) => (
                  <p key={reason} className="text-sm">
                    {reason}.
                  </p>
                ))}
                <label className={CHOICE_CLASS}>
                  <input
                    type="checkbox"
                    checked={decisions[row.line] === "skip"}
                    onChange={({ target }) => {
                      const next = { ...decisions };
                      if (target.checked) next[row.line] = "skip";
                      else delete next[row.line];
                      onChange(next);
                    }}
                    className={BOX_CLASS}
                  />
                  <span>
                    Skip
                    <span className="sr-only"> {lines(row).toLowerCase()}</span>
                  </span>
                </label>
              </>
            )}
          </LongList>
        </Group>
      )}
      {duplicates.length > 0 && (
        <Group
          one="possible duplicate"
          many="possible duplicates"
          size={duplicates.length}
          explanation="Skip those that are the same transaction. Two purchases of the same amount on one day can both be real."
          actions={both(duplicates)}
        >
          {openRows(duplicates)}
        </Group>
      )}
      {joined.length > 0 && (
        <Group
          one="row spread over several lines"
          many="rows spread over several lines"
          size={joined.length}
          explanation={`Some banks write a name on two lines. ${STRAY_QUOTE}`}
          actions={both(joined)}
        >
          {openRows(joined)}
        </Group>
      )}
      {ready.length > 0 && (
        <details
          open={ready.length <= FIRST}
          className="rounded-2xl bg-page p-4 sm:p-5"
        >
          <summary className="min-h-11 cursor-pointer content-center text-lg font-bold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink">
            {count(ready.length)} {ready.length === 1 ? "row" : "rows"} ready to
            add
          </summary>
          <LongList rows={ready}>
            {(row) => <RowText row={row} currency={currency} />}
          </LongList>
        </details>
      )}
    </div>
  );
}
