import { Monitor } from "lucide-react";
import { Wordmark } from "../../components/wordmark";
import { hideOnVercel } from "../hide-on-vercel";
import { ManualAccountsPreviewClient } from "./preview-client";

export const metadata = {
  title: "Manual accounts preview · aadaa",
  description:
    "Standalone synthetic fixture preview for manual account creation, renaming, dated balance updates, and archiving.",
};

export default function ManualAccountsPreviewPage() {
  hideOnVercel();
  return (
    <>
      <header className="border-b border-ink/10">
        <div className="wrap flex items-center justify-between gap-4 py-5">
          <div className="flex min-w-0 items-center">
            <Wordmark />
          </div>
          <span className="flex shrink-0 items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm text-ink">
            <Monitor size={15} aria-hidden />
            Synthetic preview
          </span>
        </div>
      </header>

      <main className="wrap py-9 sm:py-12">
        <section className="mb-8 max-w-2xl">
          <h1 className="font-semibold text-3xl tracking-tight text-ink sm:text-5xl">
            Manual accounts
          </h1>
          <p className="mt-3 text-sm leading-6 text-muted sm:text-base">
            Preview creating an asset or debt, renaming it, recording dated
            balance updates, and confirming or canceling archive with full
            history retained.
          </p>
        </section>

        <ManualAccountsPreviewClient />
      </main>
    </>
  );
}
