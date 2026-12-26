"use client";

import { Download, Trash2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { validateAuthenticatorCode } from "../../components/auth/auth.validation";
import { CodeForm } from "../../components/auth/code-form";
import { saveFile } from "../../components/save-file";
import {
  ERROR_BOX_CLASS,
  ICON_CLASS,
  NOTICE_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../../components/transactions/transactions.styles";
import { type DeletionRequest, isUnsure } from "./deletion";
import type { PrivacySource } from "./private";

type Task = "download" | "delete";

const CODE_LABEL = "New code from your authenticator app";
const LIST_CLASS = "mt-2 list-disc space-y-1 pl-5";

/** Lets the person who is signed in take their data or delete it. */
export function YourData({
  source,
  deletion,
  onDeleted,
}: {
  source: PrivacySource;
  /** The last request to delete, which can come from an earlier visit. */
  deletion: DeletionRequest | null;
  onDeleted: () => void;
}) {
  const id = useId();
  const downloadRef = useRef<HTMLHeadingElement>(null);
  const deleteRef = useRef<HTMLHeadingElement>(null);
  const warningRef = useRef<HTMLHeadingElement>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [downloading, setDownloading] = useState(false);
  const deleting =
    deletion?.state === "checking" || deletion?.state === "waiting";
  const unsure = isUnsure(deletion);
  const busy = downloading || deleting;
  const [agreed, setAgreed] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const unsureRef = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (task === "delete") warningRef.current?.focus();
  }, [task]);

  function begin(next: Task | null) {
    setTask(next);
    setAgreed(false);
    setRefusal(null);
    setSaved(false);
  }

  function cancel() {
    // The button that was pressed goes away.
    (task === "delete" ? deleteRef : downloadRef).current?.focus();
    begin(null);
  }

  async function download(code: string) {
    setDownloading(true);
    setRefusal(null);
    const { value, problem } = await source.download(code);
    setDownloading(false);
    if (problem !== undefined) return setRefusal(problem);
    saveFile(value, "aadaa-export", "zip");
    begin(null);
    setSaved(true);
    downloadRef.current?.focus();
  }

  async function deleteEverything(code: string) {
    setRefusal(null);
    const result = await source.deleteEverything(code);
    if (result.state === "started") return onDeleted();
    if (result.state === "refused") return setRefusal(result.problem);
    // Render first, so that the box exists and can take the focus.
    flushSync(() => {});
    unsureRef.current?.focus();
  }

  let deleteStatus = "";
  if (deleting) deleteStatus = "Checking the code and asking for the deletion…";
  else if (deletion?.state === "refused" && !unsure && task !== "delete")
    // The form shows the reason, but it is gone after a visit to another page.
    deleteStatus = "Your last request did not go through. Nothing was deleted.";

  const form = {
    label: CODE_LABEL,
    validate: validateAuthenticatorCode,
    refusal,
  };
  const cancelButton = (
    <button
      type="button"
      disabled={busy}
      onClick={cancel}
      className={`${SECONDARY_BUTTON_CLASS} mt-3 w-full`}
    >
      Cancel
    </button>
  );
  const section = {
    className: `${TILE_CLASS} text-ink`,
  };
  const heading = {
    tabIndex: -1,
    className:
      "w-fit rounded-lg mt-4 text-2xl font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink",
  };

  return (
    <div
      // Side by side they are equally tall, until one of them opens.
      className={`grid gap-4 wrap-anywhere lg:grid-cols-2 ${task ? "items-start" : ""}`}
    >
      <section {...section} aria-labelledby={`${id}-download`}>
        <span aria-hidden="true" className={ICON_CLASS}>
          <Download size={20} />
        </span>
        <h2 {...heading} id={`${id}-download`} ref={downloadRef}>
          Download your data
        </h2>
        <div className="mt-3 space-y-3 leading-7 text-muted">
          <p>
            You get one ZIP file with your accounts, balances, transactions,
            your changes to them, holdings, bank connections, a list of your
            uploads, and our records of what you did and which pages you opened.
            Each opens in a spreadsheet.
          </p>
          <p>
            It leaves out your sign-in details, the keys to your bank
            connections, uploads you have not confirmed, and technical records
            of our background work.
          </p>
        </div>
        <p
          role="status"
          className={
            saved || downloading ? "mt-4 text-sm leading-6 text-ink" : "sr-only"
          }
        >
          {downloading
            ? "Checking the code and preparing your file…"
            : saved
              ? "Your download has started. The file is not encrypted, so keep it somewhere safe."
              : ""}
        </p>
        {task === "download" ? (
          <>
            <CodeForm
              {...form}
              legend="Confirm it is you"
              submit="Download"
              disabled={busy}
              focusFirst
              onSubmit={(code) => void download(code)}
            />
            {cancelButton}
          </>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={() => begin("download")}
            className={`${SECONDARY_BUTTON_CLASS} mt-5`}
          >
            Download my data
          </button>
        )}
      </section>

      <section {...section} aria-labelledby={`${id}-delete`}>
        <span aria-hidden="true" className={ICON_CLASS}>
          <Trash2 size={20} />
        </span>
        <h2 {...heading} id={`${id}-delete`} ref={deleteRef}>
          Delete everything
        </h2>
        <p className="mt-3 leading-7 text-muted">
          Erases all your data and your sign-in. This can’t be undone, so
          download your data first if you want to keep a copy.
        </p>
        {task === "delete" ? (
          <>
            <div className="mt-6 space-y-5 text-sm leading-6">
              <div>
                <h3
                  ref={warningRef}
                  tabIndex={-1}
                  className="w-fit rounded-lg font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
                >
                  What is erased
                </h3>
                <ul className={LIST_CLASS}>
                  <li>
                    Your accounts, balances, transactions, holdings and uploads,
                    with every change you made.
                  </li>
                  <li>
                    Your bank connections. We keep the key to each one only
                    until our access has ended, usually for up to about a week.
                  </li>
                  <li>
                    Your sign-in, with your email address, authenticator apps
                    and passkeys.
                  </li>
                  <li>
                    Our records of what you changed, when you signed in and
                    which pages you opened.
                  </li>
                </ul>
              </div>
              <div>
                <h3 className="font-semibold">What stays</h3>
                <ul className={LIST_CLASS}>
                  <li>
                    A small record of the deletion: a random ID and dates. It
                    has no name, email, bank or amount.
                  </li>
                  <li>Backups, which keep a copy for up to 7 days.</li>
                  <li>
                    Totals of how often each page was opened. They name nobody.
                  </li>
                  <li>
                    One total for all deleted accounts. We add how many banks
                    you had linked, how many shared investments and how often we
                    updated them each month. It has no ID, name, bank or amount.
                  </li>
                  <li>
                    Sign-in and server logs until they expire. They can hold
                    your email address, internet addresses, words you searched
                    for, and IDs of you and your bank connections.
                  </li>
                  <li>
                    Emails we sent you, which our email service keeps for up to
                    30 days.
                  </li>
                  <li>
                    What Plaid keeps under its own rules, if you connected a
                    bank. A bank that never confirms the end of our access may
                    still list aadaa. You can remove it there or at
                    my.plaid.com.
                  </li>
                </ul>
              </div>
            </div>
            <label
              className={`${NOTICE_BOX_CLASS} mt-6 min-h-11 cursor-pointer flex-wrap`}
            >
              <input
                type="checkbox"
                checked={agreed}
                disabled={busy}
                onChange={(event) => {
                  setAgreed(event.target.checked);
                  // The form would take the focus back to the refused code.
                  setRefusal(null);
                }}
                className="mt-0.5 mr-1 size-5 shrink-0 accent-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
              />
              <span className="min-w-0 flex-1 basis-40">
                I understand that nobody can bring my data back.
              </span>
            </label>
          </>
        ) : null}
        {/* Beside the button, because the lists above fill a phone's screen. */}
        <p
          role="status"
          className={
            deleteStatus ? "mt-4 text-sm leading-6 text-ink" : "sr-only"
          }
        >
          {deleteStatus}
        </p>
        {unsure ? (
          <p
            ref={unsureRef}
            role="alert"
            tabIndex={-1}
            className={`${ERROR_BOX_CLASS} mt-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink`}
          >
            We could not confirm that the deletion started. Try again with the
            next code that your app shows. If you get signed out, it probably
            did start.
          </p>
        ) : null}
        {task === "delete" ? (
          <>
            <CodeForm
              {...form}
              legend="Confirm the deletion"
              submit="Delete everything for good"
              disabled={busy || !agreed}
              onSubmit={(code) => void deleteEverything(code)}
            />
            {cancelButton}
          </>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={() => begin("delete")}
            className={`${SECONDARY_BUTTON_CLASS} mt-5`}
          >
            Delete everything
          </button>
        )}
      </section>
    </div>
  );
}
