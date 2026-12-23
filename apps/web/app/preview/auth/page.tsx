import { Layers, Monitor } from "lucide-react";
import { AuthPreviewClient } from "./preview-client";

export const metadata = {
  title: "Authentication preview · Folio",
  description:
    "Standalone synthetic fixture preview for Folio sign-in, identity verification, MFA challenge, loading/error/retry states, and sign-out confirmation.",
};

export default function AuthPreviewPage() {
  return (
    <>
      <header className="border-b border-black/10">
        <div className="wrap flex items-center justify-between gap-4 py-5">
          <div className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-[#163e34]">
            <Layers aria-hidden="true" />
            Folio
          </div>
          <span className="flex shrink-0 items-center gap-2 rounded-full bg-[#e6eee4] px-3 py-1.5 text-sm text-[#163e34]">
            <Monitor size={15} aria-hidden="true" />
            Synthetic preview
          </span>
        </div>
      </header>

      <main className="wrap py-9 sm:py-12">
        <section className="mb-8 max-w-2xl">
          <h1 className="font-serif text-3xl tracking-tight text-[#163e34] sm:text-5xl">
            Authentication
          </h1>
          <p className="mt-3 text-sm leading-6 text-[#38544b] sm:text-base">
            Preview sign-in, identity verification, multi-factor verification,
            pending/error/retry feedback, and sign-out confirmation with mock
            callbacks only.
          </p>
        </section>

        <AuthPreviewClient />
      </main>
    </>
  );
}
