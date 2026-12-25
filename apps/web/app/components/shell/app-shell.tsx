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
    <>
      <a
        href="#main-content"
        className="fixed top-3 left-3 z-20 -translate-y-20 rounded-full bg-action px-4 py-2.5 text-sm font-medium text-white focus:translate-y-0 focus:outline-2 focus:outline-offset-2 focus:outline-ink"
      >
        Skip to main content
      </a>
      <div className="lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
        <header className="flex flex-wrap items-center justify-between gap-y-4 border-b border-ink/10 pt-4 lg:sticky lg:top-0 lg:h-dvh lg:flex-col lg:flex-nowrap lg:items-stretch lg:justify-start lg:gap-y-8 lg:overflow-y-auto lg:border-r lg:border-b-0 lg:px-4 lg:py-7">
          <div className="flex min-w-0 items-center pl-[5%] lg:pl-3">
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
          </div>
          <div className={`contents ${hideMenu ? "invisible" : ""}`}>
            {session || (
              <span className="mr-[5%] flex items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm lg:order-last lg:mt-auto lg:mr-0 lg:self-start">
                <Monitor size={15} aria-hidden />
                Demo
              </span>
            )}
            <MainNav />
          </div>
        </header>
        <main id="main-content" tabIndex={-1} className="pb-6 outline-none">
          <div className="wrap">
            {!session && (
              <p className="mt-4 rounded-2xl bg-soft px-4 py-3 text-sm text-muted">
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
    </>
  );
}
