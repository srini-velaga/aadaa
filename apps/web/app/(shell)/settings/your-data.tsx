"use client";

import { ChevronRight } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { useAttention } from "../../components/attention";
import { validateAuthenticatorCode } from "../../components/auth/auth.validation";
import { CodeForm } from "../../components/auth/code-form";
import { saveFile } from "../../components/save-file";
import {
  ERROR_BOX_CLASS,
  NOTICE_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "../../components/transactions/transactions.styles";
import { type DeletionRequest, isUnsure, lastTold, noteTold } from "./deletion";
import type { PrivacySource } from "./private";

type Task = "download" | "delete";

const CODE_LABEL = "New code from your authenticator app";
const LIST_CLASS = "mt-2 list-disc space-y-1 pl-5";

/** A line that opens what it names. */
function Line({
  id,
  open,
  busy,
  note,
  danger = false,
  buttonRef,
  onPress,
  children,
}: {
  id: string;
  open: boolean;
  busy: boolean;
  note: string;
  danger?: boolean;
  buttonRef: React.Ref<HTMLButtonElement>;
  onPress: () => void;
  children: ReactNode;
}) {
  return (
    <>
      <h3>
        <button
          id={id}
          ref={buttonRef}
          type="button"
          aria-expanded={open}
          aria-disabled={busy}
          onClick={onPress}
          className={`group flex min-h-11 w-full cursor-pointer items-center justify-between gap-3 rounded-lg text-left font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-disabled:cursor-progress ${danger ? "text-error" : ""}`}
        >
          {children}
          <ChevronRight
            size={18}
            aria-hidden
            className="shrink-0 text-muted group-aria-expanded:rotate-90"
          />
        </button>
      </h3>
      {open ? null : <p className="text-sm leading-6 text-muted">{note}</p>}
    </>
  );
}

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
  const downloadRef = useRef<HTMLButtonElement>(null);
  const deleteRef = useRef<HTMLButtonElement>(null);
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
  // A refusal is news once, also if it came while another page was open.
  const [known] = useState(lastTold);
  useEffect(() => {
    if (!deleting) noteTold(deletion);
  }, [deletion, deleting]);
  useAttention(
    deleting ? "waiting" : unsure || deletion !== known ? deletion : null,
  );
  useAttention(refusal);
  useAttention(saved);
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

  // The lines stay focusable while busy, so that a failure keeps the person's place.
  function press(pressed: Task) {
    if (!busy) begin(task === pressed ? null : pressed);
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
  const part = "border-t border-hairline py-3";

  return (
    <>
      <section className={part} aria-labelledby={`${id}-download`}>
        <Line
          id={`${id}-download`}
          open={task === "download"}
          busy={busy}
          note="A copy in one ZIP file. Asks for a code from your authenticator app."
          buttonRef={downloadRef}
          onPress={() => press("download")}
        >
          Download my data
        </Line>
        {task === "download" ? (
          <div className="mt-1 space-y-3 text-sm leading-6 text-muted">
            <p>
              You get one ZIP file with your accounts, balances, transactions,
              your changes to them, holdings, bank connections, a list of your
              uploads, and our records of what you did and which pages you
              opened. Each opens in a spreadsheet.
            </p>
            <p>
              It leaves out your sign-in details, the keys to your bank
              connections, uploads you have not confirmed, and technical records
              of our background work.
            </p>
          </div>
        ) : null}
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
        ) : null}
      </section>

      <section className={`${part} pb-0`} aria-labelledby={`${id}-delete`}>
        <Line
          id={`${id}-delete`}
          open={task === "delete"}
          busy={busy}
          note="All your data and your sign-in, for good. You see what goes and confirm first."
          danger
          buttonRef={deleteRef}
          onPress={() => press("delete")}
        >
          Delete everything
        </Line>
        {task === "delete" ? (
          <>
            <p className="mt-1 text-sm leading-6 text-muted">
              Erases all your data and your sign-in. This can’t be undone, so
              download your data first if you want to keep a copy.
            </p>
            <div className="mt-5 space-y-5 text-sm leading-6">
              <div>
                <h4
                  ref={warningRef}
                  tabIndex={-1}
                  className="w-fit rounded-lg font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
                >
                  What is erased
                </h4>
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
                <h4 className="font-semibold">What stays</h4>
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
                    Emails we sent you, in our Gmail account, until we delete
                    them.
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
        ) : null}
      </section>
    </>
  );
}
