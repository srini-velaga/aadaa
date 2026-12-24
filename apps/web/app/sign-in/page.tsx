import { notFound } from "next/navigation";
import { Wordmark } from "../components/wordmark";
import { signInConfig } from "../session/config";
import { SignInClient } from "./sign-in-client";

export const metadata = {
  title: "Sign in · aadaa",
  description: "Sign in to your private data.",
};

export const dynamic = "force-dynamic";

export default function SignInPage() {
  const config = signInConfig();
  if (!config) notFound();
  return (
    <>
      <header className="border-b border-ink/10">
        <div className="wrap flex items-center py-5">
          <Wordmark />
        </div>
      </header>
      <main className="wrap py-9 sm:py-12">
        <h1 className="sr-only">Sign in</h1>
        <div className="mx-auto max-w-xl">
          <SignInClient config={config} />
        </div>
      </main>
    </>
  );
}
