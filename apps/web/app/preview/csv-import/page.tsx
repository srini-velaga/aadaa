import { Monitor } from "lucide-react";
import { Wordmark } from "../../components/wordmark";
import { CsvImportPreviewClient } from "./preview-client";

export const metadata = {
  title: "CSV import preview · aadaa",
  description:
    "Preview column mapping, row review and undo with synthetic transactions.",
};

export default function CsvImportPreviewPage() {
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
            Import transactions
          </h1>
          <p className="mt-3 text-sm leading-6 text-muted sm:text-base">
            Choose a sample CSV and review the rows before adding them to a
            manual account. Nothing leaves this page.
          </p>
        </section>

        <CsvImportPreviewClient />
      </main>
    </>
  );
}
