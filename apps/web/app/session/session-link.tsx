import Link from "next/link";
import { CircleUserRound } from "lucide-react";

/** Where the demo shows its label, the private site leads to the person's sign-in. */
export function SessionLink() {
  return (
    <Link
      href="/sign-in"
      className="mr-[5%] flex min-h-8 items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm hover:bg-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink lg:order-last lg:mt-auto lg:mr-0 lg:self-start"
    >
      <CircleUserRound size={15} aria-hidden />
      Signed in
    </Link>
  );
}
