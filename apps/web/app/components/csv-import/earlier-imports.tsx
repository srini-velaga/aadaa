"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { Loading, Retry } from "../report";
import { accountName } from "../transactions/transactions.format";
import {
  ERROR_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../transactions/transactions.styles";
import type {
  ImportAccount,
  ImportSource,
  PastImport,
} from "./csv-import.types";
import { count } from "./review-rows";

const size = ({ added }: PastImport) =>
  `${count(added)} ${added === 1 ? "transaction" : "transactions"}`;

function moment(value: string) {
  return new Date(value).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Reads the imports each time it is shown, so that a new one is among them. */
export function EarlierImports({
  source,
  accounts,
}: {
  source: ImportSource;
  accounts: readonly ImportAccount[];
}) {
  const [imports, setImports] = useState<PastImport[] | null>();
  const [selected, setSelected] = useState<PastImport>();
  const [undoing, setUndoing] = useState(false);
  const [problem, setProblem] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const reads = useRef(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  const read = useCallback(async () => {
    const mine = ++reads.current;
    const found = await source.loadImports();
    if (mine === reads.current) setImports(found);
  }, [source]);
  useEffect(() => {
    const latest = reads;
    queueMicrotask(() => void read());
    return () => {
      latest.current += 1;
    };
  }, [read]);

  async function undo({ id, file_name }: PastImport) {
    if (undoing) return;
    setUndoing(true);
    setProblem(false);
    const undone = await source.undo(id);
    setUndoing(false);
    if (!undone) {
      setProblem(true);
      // Pressing Escape again and again closes it in some browsers.
      if (!dialog.current?.open) dialog.current?.showModal();
      return;
    }
    const undone_at = new Date().toISOString();
    flushSync(() => {
      setImports((rows) =>
        rows?.map((row) => (row.id === id ? { ...row, undone_at } : row)),
      );
      setDone(`${file_name} was undone.`);
    });
    dialog.current?.close();
    heading.current?.focus();
    void read();
  }

  return (
    <section aria-labelledby="earlier-imports" className={TILE_CLASS}>
      <h2
        id="earlier-imports"
        ref={heading}
        tabIndex={-1}
        className="w-fit rounded-lg text-xl font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
      >
        Earlier imports
      </h2>
      <p role="status" className="sr-only">
        {done}
      </p>
      {imports === undefined ? (
        <div className="mt-3">
          <Loading name="Earlier imports" />
        </div>
      ) : imports === null ? (
        <div className="mt-3">
          <Retry
            name="Earlier imports"
            retry={() => {
              setImports(undefined);
              void read();
            }}
          />
        </div>
      ) : !imports.length ? (
        <p className="mt-2 leading-7 text-muted">
          No imports yet. Each one is listed here, and you can undo it.
        </p>
      ) : (
        <ul className="mt-1 -mb-3 divide-y divide-ink/10">
          {imports.map((row) => (
            <li
              key={row.id}
              className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 py-3"
            >
              <div className="min-w-0 grow basis-52">
                <p className="font-semibold">{row.file_name}</p>
                <p className="text-sm text-muted">
                  {size(row)} · {accountName(row.account_id, accounts)} ·{" "}
                  <time dateTime={row.confirmed_at}>
                    {moment(row.confirmed_at)}
                  </time>
                </p>
              </div>
              {row.undone_at ? (
                <p className="text-sm text-muted">
                  Undone{" "}
                  <time dateTime={row.undone_at}>{moment(row.undone_at)}</time>
                </p>
              ) : (
                <button
                  type="button"
                  aria-label={`Undo ${row.file_name}`}
                  aria-disabled={undoing || undefined}
                  onClick={() => {
                    if (undoing) return;
                    flushSync(() => {
                      setSelected(row);
                      setProblem(false);
                      setDone(null);
                    });
                    dialog.current?.showModal();
                  }}
                  className={SECONDARY_BUTTON_CLASS}
                >
                  Undo
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <dialog
        ref={dialog}
        aria-labelledby="undo-title"
        aria-describedby="undo-summary"
        // Its outcome is told here.
        onCancel={(event) => undoing && event.preventDefault()}
        className="m-auto w-[90%] max-w-md rounded-[1.75rem] bg-white p-6 text-ink wrap-anywhere backdrop:bg-night/40"
      >
        <h3 id="undo-title" className="text-xl font-bold tracking-tight">
          Undo this import?
        </h3>
        <p id="undo-summary" className="mt-3 leading-7">
          {selected && (
            <>
              This takes the {size(selected)} of {selected.file_name} out of{" "}
              {accountName(selected.account_id, accounts)}, with any category or
              other choice you gave them.{" "}
              {accounts.find(({ id }) => id === selected.account_id)
                ?.archived_at
                ? "This account is archived, so you can’t bring them back into it."
                : "To bring them back, import the file again."}
            </>
          )}
        </p>
        {problem && (
          <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
            We could not confirm the undo. Try again to be sure.
          </p>
        )}
        <div className="mt-5 flex flex-wrap gap-2">
          <button
            type="button"
            aria-disabled={undoing || undefined}
            onClick={() => !undoing && dialog.current?.close()}
            className={SECONDARY_BUTTON_CLASS}
          >
            Keep it
          </button>
          <button
            type="button"
            aria-disabled={undoing || undefined}
            onClick={() => selected && void undo(selected)}
            className="inline-flex min-h-11 cursor-pointer items-center rounded-full bg-error px-5 py-2 text-sm font-medium text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-disabled:cursor-progress"
          >
            {undoing ? "Undoing…" : "Undo import"}
          </button>
        </div>
      </dialog>
    </section>
  );
}
