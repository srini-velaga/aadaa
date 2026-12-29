"use client";

import { CircleUserRound, LogOut, Settings, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

const item =
  "flex min-h-11 w-full items-center gap-3 rounded-2xl px-3 text-left font-medium hover:bg-soft focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink";
const choice =
  "min-h-11 flex-1 rounded-full px-3 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink";

/** Settings and signing out. The demo has no sign-out and leads to the privacy policy. */
export function ProfileMenu({ signOut }: { signOut?: () => void }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  const [at, setAt] = useState(pathname);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const out = useRef<HTMLButtonElement>(null);
  const asked = useRef(false);
  const panel = useId();

  function close() {
    setOpen(false);
    setAsking(false);
    asked.current = false;
  }
  // Also after Back, which no click in the menu tells about.
  if (at !== pathname) {
    setAt(pathname);
    setOpen(false);
    setAsking(false);
  }
  useEffect(() => {
    if (!open) return;
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) close();
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);
  // The button that had the focus is replaced by the question, and back.
  useEffect(() => {
    if (asking) {
      asked.current = true;
      cancel.current?.focus();
    } else if (asked.current) out.current?.focus();
  }, [asking]);

  return (
    <div
      ref={root}
      className="relative"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open) return;
        close();
        trigger.current?.focus();
      }}
      onBlur={(event) => {
        const next = event.relatedTarget;
        if (next && !event.currentTarget.contains(next)) close();
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-label="Profile"
        aria-expanded={open}
        aria-controls={open ? panel : undefined}
        onClick={() => (open ? close() : setOpen(true))}
        className="grid size-11 place-items-center rounded-full bg-white hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink aria-expanded:bg-ink aria-expanded:text-white forced-colors:border"
      >
        <CircleUserRound size={20} aria-hidden />
      </button>
      {open && (
        <div
          id={panel}
          className="absolute top-full right-0 z-30 mt-2 w-60 rounded-3xl border border-ink/10 bg-white p-2 shadow-lg transition-[opacity,translate] motion-reduce:transition-none starting:-translate-y-1 starting:opacity-0"
        >
          {asking ? (
            <div role="group" aria-label="Sign out" className="p-2">
              <p className="font-semibold">Sign out of aadaa?</p>
              <p className="mt-1 text-sm leading-6 text-muted">
                This ends your session and clears your private data from every
                tab of this browser.
              </p>
              <div className="mt-3 flex gap-2">
                <button
                  ref={cancel}
                  type="button"
                  onClick={() => setAsking(false)}
                  className={choice + " border border-muted hover:bg-soft"}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => {
                    close();
                    signOut?.();
                  }}
                  className={choice + " bg-action text-white hover:bg-ink"}
                >
                  Confirm sign out
                </button>
              </div>
            </div>
          ) : (
            <ul>
              <li>
                <Link
                  href="/settings"
                  prefetch={false}
                  onClick={close}
                  aria-current={pathname === "/settings" ? "page" : undefined}
                  className={item}
                >
                  <Settings size={18} aria-hidden />
                  Settings
                </Link>
              </li>
              <li>
                {signOut ? (
                  <button
                    ref={out}
                    type="button"
                    onClick={() => setAsking(true)}
                    className={item}
                  >
                    <LogOut size={18} aria-hidden />
                    Sign out
                  </button>
                ) : (
                  <Link
                    href="/privacy"
                    prefetch={false}
                    onClick={close}
                    className={item}
                  >
                    <ShieldCheck size={18} aria-hidden />
                    Privacy
                  </Link>
                )}
              </li>
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
