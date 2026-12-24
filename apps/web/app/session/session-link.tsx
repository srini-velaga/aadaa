"use client";

import Link from "next/link";
import { CircleUserRound } from "lucide-react";
import type { SignInConfig } from "./config";
import { useSession } from "./use-session";

/** Where the demo shows its label, a real environment shows the session. */
export function SessionLink({ config }: { config: SignInConfig }) {
  const { snapshot } = useSession(config);
  return (
    <Link
      href="/sign-in"
      className="mr-[5%] flex min-h-8 items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink lg:order-last lg:mt-auto lg:mr-0 lg:self-start"
    >
      <CircleUserRound size={15} aria-hidden />
      {snapshot.sessionId ? "Signed in" : "Sign in"}
    </Link>
  );
}
