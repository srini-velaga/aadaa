import { Monitor } from "lucide-react";
import { Wordmark } from "../../components/wordmark";
import { hideOnVercel } from "../hide-on-vercel";
import { TransactionsPreviewClient } from "./preview-client";

export const metadata = {
  title: "Transactions preview · aadaa",
  description:
    "Standalone synthetic preview of the transaction list, filters and category edits.",
};

export default function TransactionsPreviewPage() {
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
            Transactions
          </h1>
          <p className="mt-3 text-sm leading-6 text-muted sm:text-base">
            Find a transaction, see why some are not counted, and set your own
            category. Synthetic data only, and nothing leaves this page.
          </p>
        </section>

        <TransactionsPreviewClient />
      </main>
    </>
  );
}
