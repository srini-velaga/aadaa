import { useCallback, useEffect, useRef, useState } from "react";

export type Result<List> =
  { ok: true; list: List } | { ok: false; error: string };
/** Without an undo, it was one itself, or it can't be undone. */
export interface Changed<List> {
  done: string;
  undo?: () => Promise<Result<List>>;
}

/**
 * A list whose every change returns all of it again. It keeps the focus in place, offers
 * to undo, and reads the list again after a change that may have been stored.
 */
export function useChanges<List>(
  initial: List,
  load: () => Promise<List | "none" | null>,
) {
  const [list, setList] = useState(initial);
  // Two can overlap, such as a save and the reading after a form was closed.
  const [waiting, count] = useState(0);
  const wait = (more: boolean) => count((n) => n + (more ? 1 : -1));
  const busy = waiting > 0;
  const [failed, fail] = useState<string>();
  // The list could not be read again after something changed.
  const [old, setOld] = useState(false);
  const [changed, setChanged] = useState<Changed<List>>();
  // The form that is open.
  const [editing, edit] = useState<string>();
  const place = useRef<HTMLDivElement>(null);
  // What gets the focus once it is there. What had it can be gone by then.
  const focus = useRef<string>(undefined);
  const shown = useRef<string>(undefined);
  const unsure = useRef(false);
  // What was asked before a change must not replace what the change returned.
  const answers = useRef(0);
  const take = useCallback((next: List) => {
    answers.current++;
    setOld(false);
    setList(next);
  }, []);
  useEffect(() => {
    shown.current = editing;
  });
  useEffect(() => {
    if (!focus.current) return;
    const target = place.current?.querySelector<HTMLElement>(
      `[data-focus="${focus.current}"]`,
    );
    if (!target) return;
    focus.current = undefined;
    target.focus();
  });

  // Counts the times that it was read.
  const reads = useRef(0);
  const read = useCallback(async () => {
    reads.current++;
    // Of two that overlap, only the later one knows the last change.
    const asked = ++answers.current;
    const next = await load();
    if (asked !== answers.current) return false;
    const known = !!next && next !== "none";
    if (known) take(next);
    else setOld(true);
    return known;
  }, [load, take]);
  const readAgain = useCallback(() => {
    unsure.current = false;
    // An undo writes all of an item, so it could take this change back too.
    setChanged(undefined);
    return read();
  }, [read]);
  /** What a change returned. It can be older than what was asked for meanwhile. */
  function takeAnswer(next: List, before: number) {
    take(next);
    if (reads.current !== before) void read();
  }

  /** Reads the list again for someone who asked for it. */
  async function retry() {
    wait(true);
    fail(undefined);
    if (await readAgain()) {
      setChanged({ done: "Up to date." });
      focus.current = "done";
    }
    wait(false);
  }

  async function run(request: Promise<Result<List>>, next: Changed<List>) {
    wait(true);
    fail(undefined);
    const before = reads.current;
    const answer = await request;
    if (answer.ok) {
      takeAnswer(answer.list, before);
      setChanged(next);
      focus.current = next.undo ? "undo" : "done";
    } else {
      fail(answer.error);
      // It may have been stored.
      await readAgain();
    }
    wait(false);
  }

  /**
   * Saves what the form with this key has, and tells the form what is wrong. Give as
   * `then` what follows if nobody left the form meanwhile.
   */
  async function saveForm(
    key: string,
    request: Promise<Result<List>>,
    { then, ...next }: Changed<List> & { then?: () => void },
  ): Promise<string | undefined> {
    // Another change would send what the list had before this one.
    wait(true);
    const before = reads.current;
    const answer = await request;
    // Another item can be open by now, or none.
    const stays = shown.current === key;
    if (answer.ok) {
      unsure.current = false;
      fail(undefined);
      takeAnswer(answer.list, before);
      setChanged(next);
      if (stays) {
        edit(undefined);
        then?.();
        focus.current = next.undo ? "undo" : "done";
      }
      wait(false);
      return;
    }
    if (stays) unsure.current = true;
    else {
      fail(answer.error);
      // It may have been stored.
      await readAgain();
    }
    wait(false);
    return answer.error;
  }

  /** After a form was left whose save may have been stored. */
  function lookUp() {
    if (!unsure.current) return;
    wait(true);
    void readAgain().finally(() => wait(false));
  }

  /** Hides what the last change did. The list takes the focus of the button. */
  function dismiss() {
    if (place.current) place.current.tabIndex = -1;
    place.current?.focus({ preventScroll: true });
    setChanged(undefined);
  }

  /** Opens a form, or a question whose button with `target` gets the focus. */
  function open(key: string | undefined, target?: string) {
    edit(key);
    if (target) focus.current = target;
    lookUp();
  }

  /** Leaves a form without saving it. Give the key to go back to its button. */
  function close(key?: string) {
    edit(undefined);
    focus.current = key;
    lookUp();
  }

  return {
    list,
    busy,
    failed,
    old,
    retry,
    changed,
    editing,
    edit: open,
    close,
    run,
    saveForm,
    readAgain,
    dismiss,
    place,
    /** For a button that waits while something is saved. */
    button: (press: () => void) =>
      ({
        type: "button",
        "aria-disabled": busy,
        onClick: () => {
          if (!busy) press();
        },
      }) as const,
  };
}
