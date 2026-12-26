import { useMemo, useRef } from "react";
import { formatTransactionDate } from "../transactions/transactions.format";
import {
  NOTICE_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../transactions/transactions.styles";
import { Choice } from "./choice";
import type { ImportAccount, Mapping, Problems } from "./csv-import.types";
import { fits, type CsvFile } from "./read-csv";
import {
  isAccepted,
  isCutOff,
  readAmount,
  readDate,
  readMerchant,
  readOneOfTwo,
} from "./read-values";
import { count, money } from "./review-rows";
import { isUneven, suggestFormat, suggestSign } from "./suggest";

export type Suggested = readonly (keyof Mapping)[];

const LABELS = {
  date: "Date",
  merchant: "Merchant",
  amount: "Amount",
  out: "Money out",
  in: "Money in",
};
/** The columns that a file needs, in the order in which they are asked for. */
export const columnsOf = ({ layout }: Mapping) =>
  layout === "one"
    ? (["date", "merchant", "amount"] as const)
    : (["date", "merchant", "out", "in"] as const);
const LAYOUTS = [
  { value: "one", label: "In one column" },
  { value: "two", label: "In two columns" },
];
const FORMATS = [
  { value: "YYYY-MM-DD", label: "YYYY-MM-DD, such as 2026-12-04" },
  { value: "MM/DD/YYYY", label: "MM/DD/YYYY, such as 12/04/2026" },
  { value: "MM/DD/YY", label: "MM/DD/YY, such as 12/04/26" },
];
const SIGNS = [
  { value: "money_in", label: "Money in" },
  { value: "money_out", label: "Money out" },
];
const SAMPLE = 3;

const list = (names: readonly string[]) =>
  new Intl.ListFormat("en-US").format(names.map((name) => `“${name}”`));

/** Columns that can't be chosen, and why. */
function Unusable({ file }: { file: CsvFile }) {
  const { doubled, unnamed } = file;
  const notes = [
    isUneven(file) &&
      "Most rows don’t line up with the first row, so nothing could be suggested. If your bank put other lines above the column names, delete them in the file and choose it again.",
    doubled.length > 0 &&
      `More than one column is called ${list(doubled)}, so they can’t be told apart. To use one, give it a name of its own in the file and choose it again.`,
    unnamed > 0 &&
      `${unnamed === 1 ? "One column has" : `${count(unnamed)} columns have`} no name, so you can’t choose ${unnamed === 1 ? "it" : "them"}. To use one, name it in the first row of the file and choose it again.`,
  ].filter(Boolean);
  if (!notes.length) return null;
  return (
    <div className={`${NOTICE_BOX_CLASS} flex-col`}>
      {notes.map((note) => (
        <p key={String(note)}>{note}</p>
      ))}
    </div>
  );
}

/** The first rows as the choices so far would read them. */
function Sample({
  file,
  account: { currency },
  mapping,
}: {
  file: CsvFile;
  account: ImportAccount;
  mapping: Mapping;
}) {
  const { date, format, merchant, layout, amount, positive } = mapping;
  const amountColumns = layout === "one" ? [amount] : [mapping.out, mapping.in];
  const unread = <span className="text-error">Can’t be read</span>;
  const cell = (cells: string[], name: string) =>
    cells[file.header.indexOf(name)];
  return (
    <section
      aria-labelledby="import-sample"
      className="rounded-2xl bg-page p-4 sm:p-5"
    >
      <h3 id="import-sample" className="text-lg font-bold">
        How the first rows are read
      </h3>
      <ul className="mt-1 -mb-2 divide-y divide-ink/10">
        {file.rows.slice(0, SAMPLE).map((cells, at) => {
          if (!fits(cells, file))
            return (
              <li key={at} className="py-3 text-sm text-error">
                This row doesn’t line up with the column names.
              </li>
            );
          const read = format && readDate(cell(cells, date) ?? "", format);
          const day = read && isAccepted(read) ? read : null;
          const [first = "", second = ""] = amountColumns.map((name) =>
            cell(cells, name),
          );
          const isSplit = amountColumns.some(
            (name) =>
              // Nothing or a zero leaves the amount to the other column.
              (layout === "one" || /[^ $0.]/.test(cell(cells, name) ?? "")) &&
              isCutOff(cells.slice(file.header.indexOf(name))),
          );
          const value = isSplit
            ? null
            : layout === "two"
              ? readOneOfTwo(first, second, currency)
              : positive && readAmount(first, currency, positive);
          return (
            <li
              key={at}
              className="flex items-start justify-between gap-4 py-3"
            >
              <div className="min-w-0">
                <p className="font-semibold">
                  {merchant
                    ? readMerchant(cell(cells, merchant) ?? "") ||
                      "Unknown merchant"
                    : "No merchant column yet"}
                </p>
                <p className="text-sm">
                  {!date
                    ? "No date column yet"
                    : !format
                      ? `${cell(cells, date) || "Empty"}, no date format yet`
                      : day
                        ? formatTransactionDate(day)
                        : unread}
                </p>
              </div>
              <p className="shrink-0 text-right font-semibold tabular-nums">
                {!amountColumns.every(Boolean) ? (
                  <span className="text-sm font-normal">No amount yet</span>
                ) : layout === "one" && !positive ? (
                  <>
                    {first || "Empty"}
                    <span className="block text-sm font-normal">
                      In or out?
                    </span>
                  </>
                ) : value ? (
                  money(value, currency)
                ) : (
                  unread
                )}
              </p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Asks what is where in a file, with what its names and values make clear filled in. */
export function MatchColumns({
  file,
  account,
  mapping,
  suggested,
  problems,
  onChange,
}: {
  file: CsvFile;
  account: ImportAccount;
  mapping: Mapping;
  suggested: Suggested;
  problems: Problems;
  onChange: (
    field: keyof Mapping,
    mapping: Mapping,
    suggested: Suggested,
  ) => void;
}) {
  const sign = useMemo(
    () => suggestSign(file, mapping.amount, account),
    [file, mapping.amount, account],
  );
  const way =
    sign && typeof sign !== "string" && sign.positive === "money_in"
      ? "money in"
      : "money out";
  const signChoice = useRef<HTMLDivElement>(null);
  const options = file.columns.map((name) => ({ value: name, label: name }));
  const chosen: string[] = columnsOf(mapping).map((field) => mapping[field]);
  const ignored = [...new Set(file.header)].filter(
    (name) => name && !chosen.includes(name),
  );

  function change(field: keyof Mapping, value: string) {
    const next = { ...mapping, [field]: value } as Mapping;
    let marks = suggested.filter((name) => name !== field);
    // Another column can be written in another way. A format that they chose stays.
    if (field === "date" && (!mapping.format || marks.includes("format"))) {
      next.format = suggestFormat(file, value);
      marks = marks.filter((name) => name !== "format");
      if (next.format) marks.push("format");
    }
    // The sign was chosen for the amounts of the other column.
    if (field === "amount") next.positive = "";
    onChange(field, next, marks);
  }

  const column = (field: ReturnType<typeof columnsOf>[number]) => (
    <Choice
      label={LABELS[field]}
      value={mapping[field]}
      options={options}
      suggested={suggested.includes(field)}
      hint={
        mapping[field] &&
        `In the first row: ${file.rows[0]?.[file.header.indexOf(mapping[field])] || "empty"}`
      }
      problem={problems[field]}
      onChange={(value) => change(field, value)}
    />
  );

  return (
    <>
      <p className="max-w-prose leading-7">
        {suggested.length
          ? "We filled in what this file makes clear. Compare it with the rows below, and change what is wrong."
          : "Say what is where in this file."}
      </p>
      <Unusable file={file} />
      <div className="grid gap-5 sm:grid-cols-3">
        {column("date")}
        <Choice
          label="Date format"
          value={mapping.format}
          options={FORMATS}
          suggested={suggested.includes("format")}
          problem={problems.format}
          onChange={(value) => change("format", value)}
        />
        {column("merchant")}
        <Choice
          label="Amounts are"
          value={mapping.layout}
          options={LAYOUTS}
          suggested={suggested.includes("layout")}
          settled
          hint={
            mapping.layout === "one"
              ? "Choose two columns if money out and money in have one each, such as Debit and Credit."
              : "Each row then has an amount in one of the two, without a minus sign."
          }
          onChange={(value) => change("layout", value)}
        />
        {mapping.layout === "two" ? (
          <>
            {column("out")}
            {column("in")}
          </>
        ) : (
          <>
            {column("amount")}
            <div ref={signChoice} className="min-w-0">
              <Choice
                label="An amount without a minus sign is"
                value={mapping.positive}
                options={SIGNS}
                hint={
                  typeof sign === "string" ? (
                    <span className="text-warning">
                      No amount that can be read has a minus sign. Your choice
                      counts for every row, so it fits only if all of them went
                      the same way.
                    </span>
                  ) : sign ? (
                    `${sign.reason} So a plain one is probably ${way}.`
                  ) : (
                    "Card files often list purchases without one. Then choose money out."
                  )
                }
                problem={problems.positive}
                onChange={(value) => change("positive", value)}
              />
              {sign && typeof sign !== "string" && !mapping.positive && (
                <button
                  type="button"
                  className={`${SECONDARY_BUTTON_CLASS} mt-2`}
                  onClick={() => {
                    change("positive", sign.positive);
                    // The button goes away.
                    signChoice.current?.querySelector("select")?.focus();
                  }}
                >
                  Use {way}
                </button>
              )}
            </div>
          </>
        )}
      </div>
      {file.rows.length > 0 && (
        <Sample file={file} account={account} mapping={mapping} />
      )}
      {chosen.every(Boolean) && ignored.length > 0 && (
        <p className="max-w-prose text-sm leading-6 text-muted">
          Ignored and not saved: {list(ignored)}.
        </p>
      )}
    </>
  );
}
