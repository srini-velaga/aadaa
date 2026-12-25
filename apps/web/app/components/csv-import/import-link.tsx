"use client";

import { Upload } from "lucide-react";
import Link from "next/link";
import { startWith } from "./start-with";

/** Opens the import, with the account already chosen where there is one. */
export function ImportLink({
  accountId = null,
  className,
}: {
  accountId?: string | null;
  className: string;
}) {
  return (
    <Link
      href="/transactions/import"
      onClick={() => startWith(accountId)}
      className={className}
    >
      <Upload size={16} aria-hidden />
      Import transactions
    </Link>
  );
}
