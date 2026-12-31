"use client";

import { CircleUserRound, LogOut, Settings, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

const item =
  "flex min-h-11 w-full items-center gap-3 rounded-2xl px-3 text-left font-medium hover:bg-soft focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ink";

/** Settings and signing out. The demo has no sign-out and leads to the privacy policy. */
export function ProfileMenu({ signOut }: { signOut?: () => void }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(pathname);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useId();

  const close = () => setOpen(false);
  // Also after Back, which no click in the menu tells about.
  if (at !== pathname) {
    setAt(pathname);
    setOpen(false);
  }
  useEffect(() => {
    if (!open) return;
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) close();
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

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
                  type="button"
                  onClick={() => {
                    close();
                    signOut();
                  }}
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
        </div>
      )}
    </div>
  );
}
