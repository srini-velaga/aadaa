import Link from "next/link";
import type { ReactNode } from "react";
import { HomeLandscape } from "./home/landscape";
import { Wordmark } from "./wordmark";

/**
 * A page for someone who is not signed in, or that needs no sign-in. It has no app
 * menu, and its tiles stand in the sky of the homepage, above the hills.
 */
export function PublicFrame({
  title,
  link,
  wide = false,
  children,
}: {
  title: string;
  link?: ReactNode;
  /** For a page to read, instead of a form. */
  wide?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="public-frame isolate flex flex-col overflow-hidden bg-mint">
      <header className="wrap flex items-center justify-between gap-3 py-5">
        <Link
          href="/"
          className="flex min-h-11 items-center focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          <Wordmark />
        </Link>
        {link}
      </header>
      <main
        id="main-content"
        tabIndex={-1}
        className="wrap pt-2 pb-8 outline-none sm:pt-6"
      >
        <h1 className="sr-only">{title}</h1>
        <div
          className={`mx-auto wrap-anywhere ${wide ? "max-w-3xl" : "max-w-xl"}`}
        >
          {children}
        </div>
      </main>
      <HomeLandscape />
    </div>
  );
}
