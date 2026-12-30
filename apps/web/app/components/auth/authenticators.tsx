"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useAttention } from "../attention";
import type { Outcome, Session } from "../../session/session";
import {
  ERROR_BOX_CLASS,
  SECONDARY_BUTTON_CLASS,
  TILE_CLASS,
} from "../transactions/transactions.styles";
import type { Authenticator, AuthenticatorSetup } from "./auth.types";
import { validateAuthenticatorCode } from "./auth.validation";
import { AuthenticatorSetupForm } from "./authenticator-setup";
import { CodeForm } from "./code-form";

type Task =
  | { kind: "add" }
  | { kind: "setup"; setup: AuthenticatorSetup }
  | { kind: "remove"; target: Authenticator };

const LIMIT = 2;

const added = (iso: string) =>
  new Date(iso).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });

/** The authenticators of the person who is signed in. Key it by session. */
export function Authenticators({
  actions,
  part = false,
}: {
  /** Inside a section of Settings, not a tile of its own. */
  part?: boolean;
  actions: Session["authenticators"];
}) {
  const headingId = useId();
  const Heading = part ? "h3" : "h2";
  const headingRef = useRef<HTMLHeadingElement>(null);
  const [list, setList] = useState<Authenticator[] | null>(null);
  const [loadProblem, setLoadProblem] = useState<string | null>(null);
  const [task, setTask] = useState<Task | null>(null);
  const [doing, setDoing] = useState<string | null>(null);
  const busy = doing !== null;
  const [refusal, setRefusal] = useState<string | null>(null);
  const [cancelProblem, setCancelProblem] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  useAttention(refusal ?? cancelProblem ?? notice);
  useAttention(task?.kind === "setup");

  const load = useCallback(async () => {
    const { value, problem } = await actions.list();
    // After a change that cannot be read back, the old list may be wrong.
    setList(value ?? null);
    setLoadProblem(problem ?? null);
  }, [actions]);

  useEffect(() => {
    // Nothing is set until the answer arrives.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  // For leaving the page, where nobody is left to see a failure. It does nothing
  // to a confirmed or cancelled one, or without a session.
  const setupId = task?.kind === "setup" ? task.setup.id : null;
  useEffect(() => {
    if (!setupId) return;
    return () => void actions.cancel(setupId);
  }, [actions, setupId]);

  function begin(next: Task | null) {
    setTask(next);
    setRefusal(null);
    setCancelProblem(null);
    setNotice(null);
  }

  async function attempt<T>(
    work: () => Promise<Outcome<T>>,
    then: (value: T) => void,
  ) {
    setDoing("Checking the code…");
    setRefusal(null);
    setCancelProblem(null);
    const { value, problem } = await work();
    setDoing(null);
    if (problem === undefined) then(value as T);
    else setRefusal(problem);
  }

  function finish(message: string | null) {
    begin(null);
    setNotice(message);
    // The old list must not be used while the new one is on its way.
    if (message) setList(null);
    void load();
    headingRef.current?.focus();
  }

  async function cancel() {
    if (!setupId) return finish(null);
    setDoing("Cancelling…");
    setRefusal(null);
    setCancelProblem(null);
    const { problem } = await actions.cancel(setupId);
    setDoing(null);
    if (problem === undefined) finish(null);
    else setCancelProblem(problem);
  }

  const code = {
    validate: validateAuthenticatorCode,
    disabled: busy,
    focusFirst: true,
    refusal,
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
        Authenticator apps
      </Heading>
      <p
        role="status"
        className={
          !busy && (notice || !(list || loadProblem))
            ? "mt-3 text-sm leading-6 text-muted"
            : "sr-only"
        }
      >
        {doing ??
          notice ??
          (list || loadProblem ? "" : "Loading your authenticator apps…")}
      </p>

      {loadProblem ? (
        <div role="alert" className={`${ERROR_BOX_CLASS} mt-4 flex-col`}>
          <p>Your authenticator apps could not be loaded. {loadProblem}</p>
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

      {list ? (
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
                <span className="text-muted">Added {added(item.addedAt)}</span>
              </span>
              {list.length > 1 && !task ? (
                <button
                  type="button"
                  aria-label={`Remove ${item.name}`}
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

      {list && !task && list.length < LIMIT ? (
        <>
          <p className="mt-4 text-sm leading-6 text-muted">
            Add a backup on another device, such as a tablet or an old phone. If
            you lose one, the other still signs you in. If you lose both, only
            the person who invited you can reset them.
          </p>
          <button
            type="button"
            onClick={() => begin({ kind: "add" })}
            className={`${SECONDARY_BUTTON_CLASS} mt-4`}
          >
            Add a backup
          </button>
        </>
      ) : null}

      {task?.kind === "add" ? (
        <CodeForm
          key="add"
          {...code}
          label="Code from your current authenticator"
          legend="Confirm it is you"
          submit="Continue"
          onSubmit={(value) =>
            void attempt(
              () => actions.add(value),
              (setup) => begin({ kind: "setup", setup }),
            )
          }
        />
      ) : null}

      {task?.kind === "setup" ? (
        <AuthenticatorSetupForm
          key={task.setup.id}
          setup={task.setup}
          disabled={busy}
          refusal={refusal}
          onSubmit={(value) =>
            void attempt(
              () => actions.confirm(task.setup.id, value),
              () =>
                finish("Your backup is ready. Codes from either app work now."),
            )
          }
        />
      ) : null}

      {task?.kind === "remove" ? (
        <>
          <p className="mt-5 text-sm leading-6 text-muted">
            Codes from {task.target.name} will stop working, and your other
            devices will be signed out. To confirm, enter a code from the
            authenticator you are keeping.
          </p>
          <CodeForm
            key="remove"
            {...code}
            label="Code from the one you are keeping"
            legend={`Remove ${task.target.name}`}
            submit={`Remove ${task.target.name}`}
            onSubmit={(value) =>
              void attempt(
                () => actions.remove(task.target.id, value),
                () => finish(`${task.target.name} was removed.`),
              )
            }
          />
        </>
      ) : null}

      {cancelProblem ? (
        <p role="alert" className={`${ERROR_BOX_CLASS} mt-4`}>
          {cancelProblem}
        </p>
      ) : null}
      {task ? (
        <button
          type="button"
          disabled={busy}
          onClick={() => void cancel()}
          className={`${SECONDARY_BUTTON_CLASS} mt-3 w-full`}
        >
          Cancel
        </button>
      ) : null}
    </section>
  );
}
