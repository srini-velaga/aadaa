import { Monitor } from "lucide-react";
import { Wordmark } from "../../components/wordmark";
import { hideOnVercel } from "../hide-on-vercel";
import { AuthPreviewClient } from "./preview-client";

export const metadata = {
  title: "Authentication preview · aadaa",
  description:
    "Standalone synthetic fixture preview for aadaa sign-in, identity verification, MFA challenge, loading/error/retry states, and sign-out confirmation.",
};

export default function AuthPreviewPage() {
  hideOnVercel();
  return (
    <>
      <header className="border-b border-ink/10">
        <div className="wrap flex items-center justify-between gap-4 py-5">
          <div className="flex min-w-0 items-center">
            <Wordmark />
          </div>
          <span className="flex shrink-0 items-center gap-2 rounded-full bg-mint px-3 py-1.5 text-sm text-ink">
            <Monitor size={15} aria-hidden="true" />
            Synthetic preview
          </span>
        </div>
      </header>

      <main className="wrap py-9 sm:py-12">
        <section className="mb-8 max-w-2xl">
          <h1 className="font-semibold text-3xl tracking-tight text-ink sm:text-5xl">
            Authentication
          </h1>
          <p className="mt-3 text-sm leading-6 text-muted sm:text-base">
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
