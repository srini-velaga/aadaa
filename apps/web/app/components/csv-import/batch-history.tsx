"use client";

import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { Transaction } from "./csv-import.validation";

export type Batch = {
  id: number;
  file: string;
  account: string;
  date: string;
  rows: Transaction[];
};

function summary(batch: Batch) {
  return [
    `Batch ${batch.id}`,
    batch.file,
    batch.account,
    batch.date,
    `${batch.rows.length} ${batch.rows.length === 1 ? "row" : "rows"}`,
  ].join(" · ");
}

export function BatchHistory({
  batches,
  onUndo,
}: {
  batches: Batch[];
  onUndo: (id: number) => void;
}) {
  const [selected, setSelected] = useState<Batch>();
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  return (
    <section aria-labelledby="history" className="mt-8 wrap-anywhere">
      <h2
        id="history"
        ref={heading}
        tabIndex={-1}
        className="font-semibold text-2xl"
      >
        Import history
      </h2>
      {!batches.length && <p className="mt-3">No imports yet.</p>}
      <ul className="divide-y divide-ink/10">
        {batches.map((batch) => (
          <li
            key={batch.id}
            className="flex flex-wrap items-center justify-between gap-3 py-4"
          >
            <p>{summary(batch)}</p>
            <button
              className="py-2 font-semibold text-action underline"
              aria-label={`Undo batch ${batch.id} from ${batch.file}`}
              onClick={() => {
                flushSync(() => setSelected(batch));
                dialog.current?.showModal();
              }}
            >
              Undo
            </button>
          </li>
        ))}
      </ul>
      <dialog
        ref={dialog}
        onClose={(event) => {
          if (!event.currentTarget.open) setSelected(undefined);
        }}
        aria-labelledby="undo-title"
        aria-describedby="undo-summary"
        className="m-auto w-[90%] max-w-md rounded-3xl bg-white p-6 text-ink backdrop:bg-ink/40"
      >
        <h3 id="undo-title" className="font-semibold text-2xl">
          Undo this import?
        </h3>
        <p id="undo-summary" className="my-4">
          {selected && summary(selected)}. Only the rows in this batch will be
          removed.
        </p>
        <div className="flex flex-wrap gap-4">
          <button
            className="p-2 underline"
            onClick={() => dialog.current?.close()}
          >
            Cancel
          </button>
          <button
            className="rounded-full bg-error px-4 py-3 font-semibold text-white"
            onClick={() => {
              if (!selected) return;
              dialog.current?.close();
              onUndo(selected.id);
              heading.current?.focus();
            }}
          >
            Undo import
          </button>
        </div>
      </dialog>
    </section>
  );
}
