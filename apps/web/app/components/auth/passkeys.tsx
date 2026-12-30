"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import {
  addPasskey,
  allowOne,
  listPasskeys,
  removePasskey,
} from "../../session/passkeys";
import { useAttention } from "../attention";
import type { Session } from "../../session/session";
import {
  ERROR_BOX_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../transactions/transactions.styles";
import type { Passkey } from "./auth.types";
import { validateAuthenticatorCode } from "./auth.validation";
import { CodeForm } from "./code-form";

type Task =
  | { kind: "code" }
  /** The code was right. Only the device is missing. */
  | { kind: "device"; confirmation: string }
  | { kind: "remove"; target: Passkey };

const added = (iso: string) =>
  new Date(iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });

/** The passkeys of the person who is signed in. Key it by session. */
export function Passkeys({
  session,
  supported,
  part = false,
}: {
  /** Inside a section of Settings, not a tile of its own. */
  part?: boolean;
  session: Session;
  /** Whether this browser can make one. */
  supported: boolean;
}) {
  const headingId = useId();
  const Heading = part ? "h3" : "h2";
  const headingRef = useRef<HTMLHeadingElement>(null);
  const makeRef = useRef<HTMLButtonElement>(null);
  const [list, setList] = useState<Passkey[] | null>(null);
  const [loadProblem, setLoadProblem] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [doing, setDoing] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useAttention(refusal ?? notice);
  const busy = doing !== null;

  const load = useCallback(async () => {
    const { value, problem } = await listPasskeys(session);
    // After a change that cannot be read back, the old list may be wrong.
    setList(value ?? null);
    setLoadProblem(problem ?? null);
  }, [session]);

  useEffect(() => {
    // Nothing is set until the answer arrives.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  useEffect(() => {
    // It takes the place of the form or the button that had the focus.
    if (!busy) makeRef.current?.focus();
  }, [busy]);

  function begin(next: Task | null) {
    setTask(next);
    setRefusal(null);
    setNotice(null);
  }

  function finish(message: string | null) {
    begin(null);
    setNotice(message);
    // The old list must not be used while the new one is on its way.
    if (message) setList(null);
    void load();
    headingRef.current?.focus();
  }

  async function make(confirmation: string) {
    setTask({ kind: "device", confirmation });
    setRefusal(null);
    setDoing("Follow the steps of your device…");
    const { problem, needsCode } = await addPasskey(session, confirmation);
    setDoing(null);
    if (problem === undefined)
      return finish("Your passkey is ready. Next time, it signs you in.");
    if (needsCode) setTask({ kind: "code" });
    setRefusal(problem);
  }

  async function confirm(code: string) {
    setDoing("Checking the code…");
    setRefusal(null);
    const { value, problem } = await allowOne(session, code);
    setDoing(null);
    if (problem === undefined) await make(value);
    else setRefusal(problem);
  }

  async function remove(target: Passkey, code: string) {
    setDoing("Removing it…");
    setRefusal(null);
    const { problem } = await removePasskey(session, target.id, code);
    setDoing(null);
    if (problem === undefined) finish("The passkey was removed.");
    else setRefusal(problem);
  }

  const form = {
    validate: validateAuthenticatorCode,
    disabled: busy,
    focusFirst: true,
    refusal,
    label: "Code from your authenticator app",
  };

  return (
    <section
      aria-labelledby={headingId}
      aria-busy={busy || undefined}
      className={part ? "text-ink" : `${TILE_CLASS} mt-4 text-ink`}
    >
      <Heading
        id={headingId}
        ref={headingRef}
        tabIndex={-1}
        className={`${part ? "text-lg" : "text-2xl"} w-fit rounded-lg font-bold tracking-tight focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink`}
      >
        Passkeys
      </Heading>
      <p className="mt-3 text-sm leading-6 text-muted">
        Sign in with your face, your fingerprint or your device’s PIN instead of
        two codes. The codes keep working too.
      </p>
      <p
        role="status"
        className={
          !busy && (notice || !(list || loadProblem))
            ? "mt-3 text-sm leading-6 text-muted"
            : busy
              ? "mt-3 text-sm leading-6 text-ink"
              : "sr-only"
        }
      >
        {doing ??
          notice ??
          (list || loadProblem ? "" : "Loading your passkeys…")}
      </p>

      {loadProblem ? (
        <div role="alert" className={`${ERROR_BOX_CLASS} mt-4 flex-col`}>
          <p>Your passkeys could not be loaded. {loadProblem}</p>
          <button
            type="button"
            onClick={() => {
              // The box with this button goes away.
              headingRef.current?.focus();
              setLoadProblem(null);
              void load();
            }}
            className={SECONDARY_BUTTON_CLASS}
          >
            Try again
          </button>
        </div>
      ) : null}

      {list?.length ? (
        <ul className="mt-4 divide-y divide-ink/10 rounded-2xl bg-page">
          {list.map((item) => (
            <li
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm"
            >
              <span className="min-w-0">
                <span className="block font-medium [overflow-wrap:anywhere]">
                  {item.name}
                </span>
                <span className="text-muted">
                  Added {added(item.addedAt)}
                  {item.allowed ? "" : ". Not finished, so it can’t sign in."}
                </span>
              </span>
              {!task ? (
                <button
                  type="button"
                  aria-label={`Remove ${item.name}, added ${added(item.addedAt)}`}
                  onClick={() => begin({ kind: "remove", target: item })}
                  className={SECONDARY_BUTTON_CLASS}
                >
                  Remove
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {list && !task ? (
        supported && session.hasJustSetUp() ? (
          <p className="mt-4 text-sm leading-6 text-muted">
            You have just set up your authenticator. Sign out and sign in once
            more, then you can set up a passkey here.
          </p>
        ) : supported ? (
          <button
            type="button"
            onClick={() => begin({ kind: "code" })}
            className={`${list.length ? SECONDARY_BUTTON_CLASS : PRIMARY_BUTTON_CLASS} mt-4`}
          >
            {list.length ? "Add another passkey" : "Set up a passkey"}
          </button>
        ) : (
          <p className="mt-4 text-sm leading-6 text-muted">
            This browser can’t use passkeys. Try your phone or another browser.
          </p>
        )
      ) : null}

      {task?.kind === "code" ? (
        <CodeForm
          key="code"
          {...form}
          legend="Confirm it is you"
          submit="Continue"
          onSubmit={(code) => void confirm(code)}
        />
      ) : null}

      {task?.kind === "device" && !busy ? (
        <div className="mt-5">
          {refusal ? (
            <p role="alert" className={ERROR_BOX_CLASS}>
              {refusal}
            </p>
          ) : null}
          <button
            type="button"
            ref={makeRef}
            onClick={() => void make(task.confirmation)}
            className={`${PRIMARY_BUTTON_CLASS} mt-4 w-full`}
          >
            Make the passkey
          </button>
        </div>
      ) : null}

      {task?.kind === "remove" ? (
        <>
          <p className="mt-5 text-sm leading-6 text-muted">
            This passkey won’t sign you in any more. Wherever it was used to
            sign in, you are signed out, maybe here too. Delete it on your
            device as well, so that it isn’t offered again.
          </p>
          <CodeForm
            key="remove"
            {...form}
            legend="Remove this passkey"
            submit="Remove this passkey"
            onSubmit={(code) => void remove(task.target, code)}
          />
        </>
      ) : null}

      {task ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => finish(null)}
          className={`${SECONDARY_BUTTON_CLASS} mt-3 w-full`}
        >
          Cancel
        </button>
      ) : null}
    </section>
  );
}
