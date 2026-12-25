"use client";

import { Download } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { validateAuthenticatorCode } from "../auth/auth.validation";
import { CodeForm } from "../auth/code-form";
import { saveFile } from "../save-file";
import { countTransactions } from "./transactions.format";
import {
  LABEL_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "./transactions.styles";
import type {
  DownloadFormat,
  DownloadTransactions,
  TransactionFilters,
} from "./transactions.types";

const FORMATS: { value: DownloadFormat; label: string; type: string }[] = [
  { value: "csv", label: "CSV, for a spreadsheet", type: "text/csv" },
  {
    value: "json",
    label: "JSON, for other programs",
    type: "application/json",
  },
];

/** Saves every transaction that matches the filters, also those not loaded yet. */
export function DownloadControl({
  filters,
  hasResults,
  onDownload,
}: {
  /** Those of the list on screen. */
  filters: TransactionFilters;
  hasResults: boolean;
  onDownload: DownloadTransactions;
}) {
  const id = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const [open, setOpen] = useState(false);
  // Once used it stays, because the list can change while a file is prepared.
  const [used, setUsed] = useState(false);
  const [format, setFormat] = useState(FORMATS[0]);
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [saved, setSaved] = useState("");

  useEffect(() => {
    if (open) titleRef.current?.focus();
  }, [open]);

  function close() {
    // Someone may have gone on to another part of the page. While a file is prepared
    // the form is disabled, so then nothing has the focus.
    const { activeElement } = document;
    if (
      activeElement === document.body ||
      panelRef.current?.contains(activeElement)
    )
      buttonRef.current?.focus();
    setOpen(false);
    setRefusal(null);
  }

  async function download(code: string) {
    setBusy(true);
    setRefusal(null);
    const { value, problem } = await onDownload({
      format: format.value,
      filters,
      code,
    });
    setBusy(false);
    if (problem !== undefined) return setRefusal(problem);
    if (value.transactions === 0)
      return setRefusal("No transaction matches your filters now.");
    const name = saveFile(
      new Blob([value.content], { type: format.type }),
      "aadaa-transactions",
      format.value,
    );
    setSaved(
      `${countTransactions(value.transactions)} in ${name}. The file is not encrypted, so keep it somewhere safe.`,
    );
    close();
  }

  if (!hasResults && !used) return null;
  return (
    <>
      <button
        type="button"
        ref={buttonRef}
        aria-expanded={open}
        aria-controls={open ? `${id}-panel` : undefined}
        aria-disabled={busy}
        onClick={() => {
          if (busy) return;
          if (open) return close();
          setSaved("");
          setUsed(true);
          setOpen(true);
        }}
        className={SECONDARY_BUTTON_CLASS}
      >
        <Download size={16} aria-hidden />
        Download
      </button>
      <p
        role="status"
        className={
          saved || busy
            ? "w-full text-sm leading-6 wrap-anywhere text-ink"
            : "sr-only"
        }
      >
        {busy ? "Checking the code and preparing your file…" : saved}
      </p>
      {open ? (
        <section
          id={`${id}-panel`}
          ref={panelRef}
          aria-labelledby={`${id}-title`}
          className={`${TILE_CLASS} w-full`}
        >
          <h3
            id={`${id}-title`}
            ref={titleRef}
            tabIndex={-1}
            className="w-fit rounded-md text-xl font-bold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink"
          >
            Download this list
          </h3>
          <p className="mt-2 max-w-prose text-sm leading-6 text-muted">
            You get every transaction that matches your filters, also those
            further down that are not loaded yet. Money in is positive and money
            out is negative.
          </p>
          <div className="max-w-sm">
            <fieldset disabled={busy} className="mt-5">
              <legend className={LABEL_CLASS}>File type</legend>
              {FORMATS.map((option) => (
                <label
                  key={option.value}
                  className="flex min-h-11 cursor-pointer items-center gap-3 text-sm text-ink"
                >
                  <input
                    type="radio"
                    name={`${id}-format`}
                    checked={format === option}
                    onChange={() => setFormat(option)}
                    className="size-5 shrink-0 accent-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
                  />
                  {option.label}
                </label>
              ))}
            </fieldset>
            <CodeForm
              label="New code from your authenticator app"
              legend="Confirm it is you"
              submit="Download file"
              validate={validateAuthenticatorCode}
              refusal={refusal}
              disabled={busy}
              onSubmit={(code) => void download(code)}
            />
            <button
              type="button"
              aria-disabled={busy}
              onClick={() => busy || close()}
              className={`${SECONDARY_BUTTON_CLASS} mt-3 w-full`}
            >
              Cancel
            </button>
          </div>
        </section>
      ) : null}
    </>
  );
}
