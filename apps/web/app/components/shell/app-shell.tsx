import { Monitor } from "lucide-react";
import Link from "next/link";
import { CASE_STUDY } from "../links";
import { Wordmark } from "../wordmark";
import { MainNav } from "./main-nav";
import { ProfileMenu } from "./profile-menu";

export const demoIntroduction =
  "See your accounts, spending and investments in one place. This demo uses made-up data.";

export function AppShell({
  children,
  signOut,
  hideMenu = false,
}: {
  children: React.ReactNode;
  /** Given where people sign in, which has no demo label or introduction. */
  signOut?: () => void;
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
        {signOut ? (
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
          <MainNav />
          <div className="flex items-center gap-2">
            {!signOut && (
              <span className="flex items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm">
                <Monitor size={15} aria-hidden />
                Demo
              </span>
            )}
            <ProfileMenu signOut={signOut} />
          </div>
        </div>
      </header>
      <main id="main-content" tabIndex={-1} className="pb-8 outline-none">
        <div className="wrap">
          {!signOut && (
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
