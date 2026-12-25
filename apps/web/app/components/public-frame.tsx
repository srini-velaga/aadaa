import Link from "next/link";
import type { ReactNode } from "react";
import { Wordmark } from "./wordmark";

/** A page of the private site for someone who is not signed in. It has no app menu. */
export function PublicFrame({
  title,
  link,
  children,
}: {
  title: string;
  link?: ReactNode;
  children: ReactNode;
}) {
  return (
    <>
      <header className="border-b border-ink/10">
        <div className="wrap flex items-center justify-between gap-3 py-4">
          <Link
            href="/"
            className="flex min-h-11 items-center focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
          >
            <Wordmark />
          </Link>
          {link}
        </div>
      </header>
      <main
        id="main-content"
        tabIndex={-1}
        className="wrap py-9 outline-none sm:py-12"
      >
        <h1 className="sr-only">{title}</h1>
        <div className="mx-auto max-w-xl">{children}</div>
      </main>
    </>
  );
}
