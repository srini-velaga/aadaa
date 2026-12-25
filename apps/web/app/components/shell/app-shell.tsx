import { Monitor } from "lucide-react";
import Link from "next/link";
import { CASE_STUDY } from "../links";
import { Wordmark } from "../wordmark";
import { MainNav } from "./main-nav";

export const demoIntroduction =
  "See your accounts, spending and investments in one place. This demo uses made-up data.";

export function AppShell({
  children,
  session,
  hideMenu = false,
}: {
  children: React.ReactNode;
  /** Replaces the demo label and introduction where people sign in. */
  session?: React.ReactNode;
  /** Keeps the menu's place until it is known that someone is signed in. */
  hideMenu?: boolean;
}) {
  return (
    <div className="app-shell">
      <a
        href="#main-content"
        className="fixed top-[max(0.75rem,env(safe-area-inset-top))] left-[max(0.75rem,env(safe-area-inset-left))] z-30 -translate-y-40 rounded-full bg-action px-4 py-2.5 text-sm font-medium text-white focus:translate-y-0 focus:outline-2 focus:outline-offset-2 focus:outline-ink print:hidden"
      >
        Skip to main content
      </a>
      <header className="wrap flex flex-wrap items-center justify-between gap-x-6 gap-y-3 pt-5 lg:pt-6">
        {session ? (
          <Wordmark />
        ) : (
          <Link
            href="/"
            className="flex min-h-11 items-center focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <Wordmark />
          </Link>
        )}
        <div className={`contents ${hideMenu ? "invisible" : ""}`}>
          {session || (
            <span className="flex items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm lg:order-last">
              <Monitor size={15} aria-hidden />
              Demo
            </span>
          )}
          <MainNav />
        </div>
      </header>
      <main id="main-content" tabIndex={-1} className="pb-8 outline-none">
        <div className="wrap">
          {!session && (
            <p className="mt-4 text-sm text-muted">
              {demoIntroduction}{" "}
              {/* The padding makes the target 44px high without moving the text. */}
              <a
                href={CASE_STUDY}
                className="py-3.5 whitespace-nowrap text-action underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
              >
                How it was built
              </a>
            </p>
          )}
          {children}
        </div>
      </main>
    </div>
  );
}
